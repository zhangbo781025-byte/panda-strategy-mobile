#!/usr/bin/env python3
"""Matched-universe replay: frozen Round-12 rule on old 88 and independent 100 stocks."""
import json, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import stock_sector_rotation_multiround as rot
from backtest_independent_100_stock import rank_days

OLD_DATA=ROOT/"stock-pool-data.json"
OLD_POOL=ROOT/"stock-pool.json"
NEW_DATA=ROOT/"independent-100-stock-data.json"
NEW_POOL=ROOT/"independent-100-stock-pool.json"
ETF=ROOT/"recommendations.json"
REF=ROOT/"research/candidate-reference-round12.json"
OUT=ROOT/"matched-universe-comparison.json"
VARIANT="ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30"

def prepare(items, sleeve_field, old=False):
    prepared={}; exclusions=[]
    for item in items:
        code=str(item.get("code","")).zfill(6)
        sleeve=("TECH" if code in rot.TECH else "DEF" if code in rot.DEF else "OTHER") if old else item.get(sleeve_field)
        bars=sorted(item.get("history") or [],key=lambda x:rot.date(x.get("date")))
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
        if len(bars)<260: reasons.append("history_below_260")
        dates=[rot.date(x.get("date")) for x in bars]
        if len(set(dates))!=len(dates) or dates!=sorted(dates): reasons.append("duplicate_or_unsorted_dates")
        for b in bars:
            try:
                op,hi,lo,cl=[float(b[k]) for k in ("open","high","low","close")]
                if min(op,hi,lo,cl)<=0 or hi<max(op,cl,lo) or lo>min(op,cl,hi):
                    reasons.append("invalid_ohlc"); break
            except Exception:
                reasons.append("invalid_ohlc"); break
        if reasons:
            exclusions.append({"code":code,"reasons":reasons}); continue
        rows,_,_=study.build_rows(bars)
        buy,sell=base.build_trade_signals(rows)
        closes=[float(x["close"]) for x in bars]
        bydate={}
        for i,row in enumerate(rows):
            d=rot.date(row["date"])
            r20=(closes[i]/closes[i-20]-1)*100 if i>=20 else None
            r60=(closes[i]/closes[i-60]-1)*100 if i>=60 else None
            bydate[d]={"row":row,"r20":r20,"r60":r60,"trend":bool(row.get("ma20") and row.get("ma60") and row["close"]>row["ma20"]>row["ma60"])}
        prepared[code]={"rows":rows,"buy":buy,"sell":sell,"bydate":bydate,"sector":sleeve,
          "prevClose":{rot.date(rows[i]["date"]):float(rows[i-1]["close"]) if i else None for i in range(len(rows))},
          "prevDate":{rot.date(rows[i]["date"]):rot.date(rows[i-1]["date"]) if i else None for i in range(len(rows))}}
    return prepared,exclusions

def replay(name, data, pool, etf, dates, frozen_old_codes=None):
    pool_codes={str(y.get("code")).zfill(6) for y in pool.get("items",[])}
    if name=="legacy88":
        allowed=set(frozen_old_codes or [])
        items=[x for x in data.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user" and str(x.get("code")).zfill(6) in allowed]
    else:
        items=[x for x in data.get("items",[]) if str(x.get("code")).zfill(6) in pool_codes]
    prepared,excluded=prepare(items,"sleeve",old=(name=="legacy88"))
    if len(prepared)<70: raise RuntimeError(f"{name}: only {len(prepared)} valid stocks")
    labels10,regime_audit=rot.make_regimes(etf,10)
    breadth,breadth_audit=rot.make_breadth_regime(prepared,70,0.60,0.40)
    consensus,consensus_audit=rot.combine_regimes(labels10,breadth)
    ranks={w:rank_days(prepared,consensus,w) for w in (0.30,0.45,0.60,0.75)}
    labels={10:labels10,60:consensus}
    filt=base.V20_FILTERS[rot.V20]
    run_dates=[d for d in dates if d in labels10 and d in consensus]
    result={
      "universe":{"input":len(items),"eligible":len(prepared),"excluded":len(excluded),
        "TECH":sum(x["sector"]=="TECH" for x in prepared.values()),
        "DEF":sum(x["sector"]=="DEF" for x in prepared.values()),
        "OTHER":sum(x["sector"]=="OTHER" for x in prepared.values())},
      "exclusions":excluded,
      "market":{"588110":regime_audit,"breadth":breadth_audit,"consensus":consensus_audit},
      "frozenRound12":rot.run_portfolio(prepared,labels,ranks,{60:ranks},filt,VARIANT,run_dates),
      "V20_ALL":rot.run_portfolio(prepared,labels,ranks,{60:ranks},filt,"V20_ALL",run_dates)}
    return result

def main():
    old=json.loads(OLD_DATA.read_text(encoding="utf-8"))
    old_pool=json.loads(OLD_POOL.read_text(encoding="utf-8"))
    frozen=json.loads((ROOT/"research/round12-frozen-eligible-universe.json").read_text(encoding="utf-8"))
    new=json.loads(NEW_DATA.read_text(encoding="utf-8"))
    new_pool=json.loads(NEW_POOL.read_text(encoding="utf-8"))
    etf=json.loads(ETF.read_text(encoding="utf-8"))
    ref=json.loads(REF.read_text(encoding="utf-8"))
    start=ref["portfolioMetrics"]["dateStart"]; end=ref["portfolioMetrics"]["dateEnd"]
    vane=next(x for x in etf["items"] if str(x.get("code"))=="588110")
    dates=sorted({rot.date(x["date"]) for x in vane["history"] if start<=rot.date(x["date"])<=end})
    if not dates or dates[0]!=start or dates[-1]!=end: raise RuntimeError("588110 calendar does not cover frozen Round-12 window")
    a=replay("legacy88",old,old_pool,etf,dates,frozen["eligibleCodes"])
    b=replay("independent100",new,new_pool,etf,dates)
    report={"version":"matched-universe-comparison-v1","status":"RESEARCH_ONLY",
      "window":{"start":dates[0],"end":dates[-1],"sessions":len(dates)},
      "frozenOldUniverse":{"requested":frozen["requested"],"eligible":frozen["eligible"],"tech":len(frozen["tech"]),"defensive":len(frozen["defensive"]),"other":len(frozen["other"]),"sourceDataAsOf":frozen["sourceDataAsOf"]},
      "conditions":{"engine":"stock_sector_rotation_multiround.run_portfolio","variant":VARIANT,
        "signal":"same MA10 two-close confirmation; signal close then next observed stock session open",
        "cost":"same base BUY_COST/SELL_COST","benchmark":"same 588110 MA10 regime",
        "breadth":"same 60/40 two-close breadth threshold, computed independently within each universe",
        "ranking":"same 20/60-day momentum 30/70 weights and top56 percentile"},
      "legacy88":a,"independent100":b,
      "interpretation":"Universe-specific breadth and cross-sectional ranks intentionally recomputed within each pool; this isolates the effect of replacing the universe under the same engine and calendar, not an identical daily signal stream."}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"window":report["window"],"legacy88":{"universe":a["universe"],"round12":a["frozenRound12"],"v20":a["V20_ALL"]},
      "independent100":{"universe":b["universe"],"round12":b["frozenRound12"],"v20":b["V20_ALL"]}},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
