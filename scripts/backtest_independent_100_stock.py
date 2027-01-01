#!/usr/bin/env python3
"""Independent validation of the round-12 candidate on the separately selected 100 stocks."""
import json, statistics, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import stock_sector_rotation_multiround as rot

POOL=ROOT/"independent-100-stock-pool.json"
DATA=ROOT/"independent-100-stock-data.json"
ETF=ROOT/"recommendations.json"
OUT=ROOT/"independent-100-stock-backtest.json"
VARIANT="ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30"

def rank_days(prepared, labels, weight):
    days={}
    for code,p in prepared.items():
        sector=p["sector"]
        rows=p["rows"]
        for i in range(1,len(rows)):
            signal_day=rot.date(rows[i-1]["date"]); execution_day=rot.date(rows[i]["date"])
            state=labels.get(signal_day,"UNKNOWN")
            if not ((state=="BULL" and sector=="TECH") or (state=="BEAR" and sector=="DEF")): continue
            f=p["bydate"].get(signal_day)
            if not f or f["r20"] is None or f["r60"] is None: continue
            score=weight*f["r20"]+(1-weight)*f["r60"]
            days.setdefault(execution_day,[]).append((code,score,f["trend"]))
    ranks={}
    for day,vals in days.items():
        ordered=sorted(vals,key=lambda x:(x[2],x[1]),reverse=True); n=len(ordered)
        for i,(code,score,trend) in enumerate(ordered):
            ranks[(code,day)]={"rankPct":(i+1)/n,"score":score,"trend":trend,"state":labels.get(day),"universe":n}
    return ranks

def main():
    pool=json.loads(POOL.read_text(encoding="utf-8"))
    stock=json.loads(DATA.read_text(encoding="utf-8"))
    etf=json.loads(ETF.read_text(encoding="utf-8"))
    old=json.loads((ROOT/"stock-pool.json").read_text(encoding="utf-8"))
    codes={x["code"] for x in pool["items"]}
    old_codes={str(x["code"]).zfill(6) for x in old["items"]}
    assert len(codes)==100 and not codes&old_codes
    assert stock.get("ok") and stock.get("valid")==100 and stock.get("fresh")==100 and len(stock.get("items",[]))==100
    assert pool["asOf"]==stock["asOf"]
    tech={x["code"] for x in pool["items"] if x["sleeve"]=="TECH"}
    defensive={x["code"] for x in pool["items"] if x["sleeve"]=="DEF"}
    assert len(tech)==50 and len(defensive)==50 and not tech&defensive
    labels10,regime_audit=rot.make_regimes(etf,10)
    prepared={}; audits=[]
    for item in stock["items"]:
        code=item["code"]; bars=sorted(item["history"],key=lambda x:x["date"])
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
        if len(bars)<260: reasons.append("history_below_260")
        dates=[x["date"] for x in bars]
        if len(set(dates))!=len(dates): reasons.append("duplicate_dates")
        for b in bars:
            if min(float(b[k]) for k in ("open","high","low","close"))<=0: reasons.append("nonpositive_ohlc"); break
            if float(b["high"])<max(float(b["open"]),float(b["close"]),float(b["low"])) or float(b["low"])>min(float(b["open"]),float(b["close"]),float(b["high"])):
                reasons.append("invalid_ohlc"); break
        if reasons: audits.append({"code":code,"status":"EXCLUDED","reasons":reasons}); continue
        rows,_,_=study.build_rows(bars)
        buy,sell=base.build_trade_signals(rows)
        closes=[float(b["close"]) for b in bars]
        bydate={}
        for i,row in enumerate(rows):
            d=rot.date(row["date"])
            r20=(closes[i]/closes[i-20]-1)*100 if i>=20 else None
            r60=(closes[i]/closes[i-60]-1)*100 if i>=60 else None
            bydate[d]={"row":row,"r20":r20,"r60":r60,"trend":bool(row.get("ma20") and row.get("ma60") and row["close"]>row["ma20"]>row["ma60"])}
        prepared[code]={"rows":rows,"buy":buy,"sell":sell,"bydate":bydate,"sector":item["sleeve"],
          "prevClose":{rot.date(rows[i]["date"]):float(rows[i-1]["close"]) if i else None for i in range(len(rows))},
          "prevDate":{rot.date(rows[i]["date"]):rot.date(rows[i-1]["date"]) if i else None for i in range(len(rows))}}
        audits.append({"code":code,"status":"ELIGIBLE","bars":len(rows),"sleeve":item["sleeve"]})
    if len(prepared)!=100: raise RuntimeError(f"Only {len(prepared)}/100 histories passed; independent comparison blocked")
    breadth,breadth_audit=rot.make_breadth_regime(prepared,70,0.60,0.40)
    consensus,consensus_audit=rot.combine_regimes(labels10,breadth)
    labels_by_period={10:labels10,60:consensus,1:consensus}
    ranks30=rank_days(prepared,consensus,0.30)
    ranks45=rank_days(prepared,consensus,0.45)
    consensus_ranks={60:{0.30:ranks30,0.45:ranks45,0.60:ranks30,0.75:ranks45}}
    ranks_by_weight={0.30:ranks30,0.45:ranks45,0.60:ranks30,0.75:ranks45}
    # Use the full benchmark trading calendar; individual suspensions remain represented as missing stock bars.
    dates=sorted(set(consensus)&set(labels10))
    if len(dates)<260: raise RuntimeError(f"Common aligned history too short: {len(dates)}")
    filt=base.V20_FILTERS[rot.V20]
    base_result=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,"V20_ALL",dates)
    candidate=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,dates)
    exit_results={}
    for policy in ("EXIT_REGIME","EXIT_RANK","EXIT_REGIME_RANK"):
        name=VARIANT+"_"+policy
        exit_results[name]=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,name,dates)
    tech_result=rot.run_portfolio({k:v for k,v in prepared.items() if k in tech},labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,dates)
    def_result=rot.run_portfolio({k:v for k,v in prepared.items() if k in defensive},labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,dates)
    # Discovery grid only: these variants are not eligible for production until untouched
    # walk-forward folds and cost/slippage stress tests pass.
    # Chronological holdout: first 70% is discovery; final 30% is untouched validation.
    split=max(1,min(len(dates)-1,int(len(dates)*0.70)))
    discovery_dates=dates[:split]
    holdout_dates=dates[split:]
    grid=[]
    original_costs=(base.BUY_COST,base.SELL_COST)
    for threshold in (45,50,56,60,65):
        for weight in (30,45):
            for policy in ("BASE","EXIT_REGIME","EXIT_RANK","EXIT_REGIME_RANK"):
                variant=f"ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS{threshold}_W{weight}" + ("" if policy=="BASE" else "_"+policy)
                full=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,variant,dates)
                discovery=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,variant,discovery_dates)
                holdout=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,variant,holdout_dates)
                stress=[]
                for multiplier in (1.0,1.5,2.0):
                    base.BUY_COST=original_costs[0]*multiplier
                    base.SELL_COST=original_costs[1]*multiplier
                    stress.append({"costMultiplier":multiplier,**rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,variant,holdout_dates)})
                base.BUY_COST,base.SELL_COST=original_costs
                grid.append({"variant":variant,"fullSample":full,"discovery70":discovery,"holdout30":holdout,"holdoutCostStress":stress})
    base.BUY_COST,base.SELL_COST=original_costs
    sector_audit={}
    for item in pool["items"]:
        key=f'{item["sleeve"]}|{item["industry"]}'
        sector_audit[key]=sector_audit.get(key,0)+1
    report={"version":"independent-100-backtest-v1","status":"RESEARCH_ONLY","poolVersion":pool["version"],"seed":pool["seed"],"asOf":stock["asOf"],
      "universe":{"requested":100,"eligible":len(prepared),"excluded":100-len(prepared),"tech":len(tech),"defensive":len(defensive),"oldPoolOverlap":0},
      "window":{"start":dates[0],"end":dates[-1],"sessions":len(dates)},
      "strategy":{"variant":VARIANT,"entryExit":"V20 MA10 confirmation; next-session open; separate forced regime/rank exit variants are tested","regime":"588110 MA10 and independent 100-stock breadth must agree; 60/40 thresholds; otherwise sideways cash","rank":"20d/60d momentum 30/70; top 56 percentile within active sleeve","costModel":"base BUY_COST and SELL_COST; original round-12 identity not asserted; this is a new candidate"},
      "comparisons":{"V20_ALL":base_result,"NEW_CONSENSUS_NO_FORCED_EXIT":candidate,"TECH_ONLY":tech_result,"DEFENSIVE_ONLY":def_result,"EXIT_POLICY_COMPARISON":exit_results},
      "walkForward":{"method":"chronological 70% discovery / final 30% untouched holdout","discoveryEnd":discovery_dates[-1],"holdoutStart":holdout_dates[0],"holdoutEnd":holdout_dates[-1],"sessions":{"discovery":len(discovery_dates),"holdout":len(holdout_dates)},"costStressMultipliers":[1.0,1.5,2.0]},
      "discoveryGrid":grid,
      "sectorClassificationAudit":sector_audit,
      "regimeAudit":{"588110":regime_audit,"breadth":breadth_audit,"consensus":consensus_audit},
      "dataAudit":audits,"limitations":["This is a current-universe independent validation, not a survivorship-bias-free historical constituent study","A single selected universe cannot establish future return expectations","Candidate remains research-only until results and data audit are reviewed"]}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":"PASS","window":report["window"],"comparisons":report["comparisons"]},ensure_ascii=False))
if __name__=="__main__": main()
