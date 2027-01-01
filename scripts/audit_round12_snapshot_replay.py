#!/usr/bin/env python3
"""Replay the Round-12 immutable source snapshot to separate engine drift from universe effects."""
import argparse, importlib.util, json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import stock_sector_rotation_multiround as current
from backtest_independent_100_stock import rank_days
VARIANT="ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30"

def load_module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

def prepare(items,old_codes=None,old=False):
    prepared={}; exclusions=[]
    for item in items:
        code=str(item.get("code","")).zfill(6)
        if old_codes is not None and code not in old_codes: continue
        sleeve=("TECH" if code in old.TECH else "DEF" if code in old.DEF else "OTHER") if old else item.get("sleeve")
        bars=sorted(item.get("history") or [],key=lambda x:current.date(x.get("date")))
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
        if len(bars)<260: reasons.append("history_below_260")
        ds=[current.date(x.get("date")) for x in bars]
        if len(set(ds))!=len(ds) or ds!=sorted(ds): reasons.append("duplicate_or_unsorted_dates")
        for b in bars:
            try:
                op,hi,lo,cl=[float(b[k]) for k in ("open","high","low","close")]
                if min(op,hi,lo,cl)<=0 or hi<max(op,cl,lo) or lo>min(op,cl,hi): reasons.append("invalid_ohlc"); break
            except Exception: reasons.append("invalid_ohlc"); break
        if reasons: exclusions.append({"code":code,"reasons":reasons}); continue
        rows,_,_=study.build_rows(bars); buy,sell=base.build_trade_signals(rows)
        closes=[float(x["close"]) for x in bars]; bydate={}
        for i,row in enumerate(rows):
            d=current.date(row["date"])
            r20=(closes[i]/closes[i-20]-1)*100 if i>=20 else None
            r60=(closes[i]/closes[i-60]-1)*100 if i>=60 else None
            bydate[d]={"row":row,"r20":r20,"r60":r60,"trend":bool(row.get("ma20") and row.get("ma60") and row["close"]>row["ma20"]>row["ma60"])}
        prepared[code]={"rows":rows,"buy":buy,"sell":sell,"bydate":bydate,"sector":sleeve,
          "prevClose":{current.date(rows[i]["date"]):float(rows[i-1]["close"]) if i else None for i in range(len(rows))}}
    return prepared,exclusions

def run_one(engine,prepared,etf,dates_override=None):
    labels10,_=current.make_regimes(etf,10)
    labels20,_=current.make_regimes(etf,20)
    labels50,_=current.make_regimes(etf,50)
    breadth,_=current.make_breadth_regime(prepared,70,.60,.40)
    labels_by_period={10:labels10,20:labels20,50:labels50,0:breadth}
    consensus60=None
    for band,th in ((55,.55),(58,.58),(60,.60),(62,.62),(65,.65)):
        bb,_=current.make_breadth_regime(prepared,70,th,1-th)
        cons,_=current.combine_regimes(labels10,bb)
        labels_by_period[band]=cons
        if band==60: consensus60=cons
    labels_by_period[1]=consensus60
    all_label_dates=set().union(*(set(x) for x in labels_by_period.values()))
    shared_start=max(min(x) for x in labels_by_period.values() if x)
    exact_dates=sorted({d for p in prepared.values() for d in p['bydate'] if d in all_label_dates and d>=shared_start})
    dates=dates_override if dates_override is not None else exact_dates
    if dates_override is not None:
        missing_dates=sorted(set(dates)-set(exact_dates))
        if missing_dates:
            raise RuntimeError(f'Universe is missing {len(missing_dates)} dates from the frozen replay calendar; first={missing_dates[:5]}')
    ranks={w:rank_days(prepared,consensus60,w) for w in (.30,.45,.60,.75)}
    filt=base.V20_FILTERS[current.V20]
    return engine.run_portfolio(prepared,labels_by_period,ranks,{60:ranks},filt,VARIANT,dates),exact_dates

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--snapshot-root",required=True); args=ap.parse_args()
    snap=Path(args.snapshot_root)
    old_engine=load_module("round12_original_engine",snap/"scripts/stock_sector_rotation_multiround.py")
    old_data=json.loads((snap/"stock-pool-data.json").read_text(encoding="utf-8"))
    frozen=json.loads((ROOT/"research/round12-frozen-eligible-universe.json").read_text(encoding="utf-8"))
    old_etf=json.loads((snap/"recommendations.json").read_text(encoding="utf-8"))
    ref=json.loads((ROOT/"research/candidate-reference-round12.json").read_text(encoding="utf-8"))
    new_data=json.loads((ROOT/"independent-100-stock-data.json").read_text(encoding="utf-8"))
    new_pool=json.loads((ROOT/"independent-100-stock-pool.json").read_text(encoding="utf-8"))
    codes=set(frozen["eligibleCodes"])
    old_items=[x for x in old_data.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    old_prepared,old_ex=prepare(old_items,codes,old_engine)
    new_prepared,new_ex=prepare(new_data["items"],None,False)
    start=ref["portfolioMetrics"]["dateStart"]; end=ref["portfolioMetrics"]["dateEnd"]
    if len(old_prepared)!=frozen["eligible"] or len(new_prepared)!=100: raise RuntimeError(f"Universe preparation failed old={len(old_prepared)} new={len(new_prepared)}")
    old_original,old_dates=run_one(old_engine,old_prepared,old_etf)
    old_current,_=run_one(current,old_prepared,old_etf,old_dates)
    new_current,new_dates=run_one(current,new_prepared,old_etf,old_dates)
    dates=old_dates
    if dates[0]!=start or dates[-1]!=end: raise RuntimeError(f"Frozen replay date boundaries mismatch: {dates[0]}..{dates[-1]} vs {start}..{end}")
    if not set(old_dates).issubset(set(new_dates)): raise RuntimeError("New universe is missing sessions from the frozen Round-12 replay calendar")
    report={"version":"round12-snapshot-replay-v1","status":"RESEARCH_ONLY",
      "snapshotCommit":frozen["sourceCommit"],"window":{"start":dates[0],"end":dates[-1],"sessions":len(dates)},
      "originalRound12Reference":ref["portfolioMetrics"],
      "oldSnapshotOldEngine":{"universe":len(old_prepared),"exclusions":old_ex,"metrics":old_original},
      "oldSnapshotCurrentEngine":{"universe":len(old_prepared),"metrics":old_current},
      "new100CurrentEngine":{"universe":len(new_prepared),"exclusions":new_ex,"metrics":new_current},
      "comparisons":{"engineDriftOldUniverseAnnualizedPp":round(old_current["annualizedReturnPct"]-old_original["annualizedReturnPct"],4),
        "universeEffectCurrentEngineAnnualizedPp":round(new_current["annualizedReturnPct"]-old_current["annualizedReturnPct"],4),
        "originalReferenceReproductionGapPp":round(old_original["annualizedReturnPct"]-ref["portfolioMetrics"]["annualizedReturnPct"],4)},
      "conditions":{"oldDataAndEngine":"immutable git snapshot at Round-12 source commit",
        "new100":"current independent 100-stock data, but old frozen 588110 benchmark history",
        "sameWindow":True,"sameStrategyVariant":VARIANT,"sameV20Filter":True,
        "universeBreadthAndRanks":"recomputed within each universe, same formula and threshold"}}
    out=ROOT/"round12-snapshot-replay.json"; out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"window":report["window"],"reference":report["originalRound12Reference"],
      "oldSnapshotOldEngine":old_original,"oldSnapshotCurrentEngine":old_current,"new100CurrentEngine":new_current,
      "comparisons":report["comparisons"]},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
