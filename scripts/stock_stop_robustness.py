#!/usr/bin/env python3
"""Robustness validation of shortlisted stock stop rules across chronological blocks and cost stress."""
import datetime as dt, json, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
import stock_stop_grid_walkforward as grid

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"stock-stop-robustness.json"
V20_NAME="V20_R01_T01_W01_S0.40"
# Frozen shortlist selected from the prior 71-combination screen; no re-ranking on these test blocks.
CANDIDATES=[
 {"id":"NO_STOP","initial":0.0,"trailing":0.0},
 {"id":"I2.5_T0","initial":2.5,"trailing":0.0},
 {"id":"I3_T0","initial":3.0,"trailing":0.0},
 {"id":"I5_T6","initial":5.0,"trailing":6.0},
 {"id":"I0_T6","initial":0.0,"trailing":6.0},
 {"id":"I0_T8","initial":0.0,"trailing":8.0},
 {"id":"I2_T5","initial":2.0,"trailing":5.0},
 {"id":"I3.5_T8","initial":3.5,"trailing":8.0},
 {"id":"I2.5_T6","initial":2.5,"trailing":6.0}
]
COST_MULTIPLIERS=(1.0,1.5,2.0)
BLOCKS=4

def median_summary(values):
    valid=[x for x in values if x]
    keys=("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct","profitFactor")
    out={"stocks":len(valid),"trades":sum(x.get("trades",0) for x in valid)}
    for k in keys:
        nums=[x[k] for x in valid if x.get(k) is not None]
        out["median_"+k]=round(statistics.median(nums),3 if k in ("sharpe","profitFactor") else 2) if nums else None
    out["positiveStocks"]=sum(1 for x in valid if (x.get("totalReturnPct") or 0)>0)
    return out

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8"))
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    if len(items)!=88 or raw.get("ok") is not True or raw.get("poolCount")!=88 or raw.get("valid")!=88 or raw.get("fresh")!=88 or raw.get("cached",0)!=0 or raw.get("unavailable"):
        raise RuntimeError("88-stock fresh data certification failed; refusing robustness validation")
    filt=base.V20_FILTERS[V20_NAME]
    original_buy,original_sell=base.BUY_COST,base.SELL_COST
    # Results indexed by cost multiplier / chronological block / candidate.
    bucket={}
    audits=[]
    for item in items:
        code=str(item["code"])
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260:
            audits.append({"code":code,"status":"EXCLUDED","bars":len(bars)})
            continue
        try:
            rows,_,_=study.build_rows(bars)
            signals=base.build_trade_signals(rows)
            n=len(rows)
            cuts=[round(n*i/BLOCKS) for i in range(BLOCKS+1)]
            audits.append({"code":code,"status":"ELIGIBLE","bars":n,"blocks":[[rows[cuts[i]]["date"],rows[cuts[i+1]-1]["date"]] for i in range(BLOCKS)]})
            for mult in COST_MULTIPLIERS:
                base.BUY_COST=original_buy*mult
                base.SELL_COST=original_sell*mult
                for bi in range(BLOCKS):
                    lo,hi=cuts[bi],cuts[bi+1]
                    if hi-lo<30: continue
                    window=rows[lo:hi]
                    for cand in CANDIDATES:
                        result=grid.simulate(window,code,filt,signals,cand["initial"],cand["trailing"],1)
                        key=(str(mult),f"BLOCK_{bi+1}",cand["id"])
                        bucket.setdefault(key,[]).append(result.get("outOfSample"))
        except Exception as exc:
            audits.append({"code":code,"status":"ERROR","error":str(exc)})
    base.BUY_COST,base.SELL_COST=original_buy,original_sell
    results=[]
    for mult in COST_MULTIPLIERS:
        for bi in range(BLOCKS):
            for cand in CANDIDATES:
                key=(str(mult),f"BLOCK_{bi+1}",cand["id"])
                results.append({"costMultiplier":mult,"block":f"BLOCK_{bi+1}","candidate":cand["id"],
                                "metrics":median_summary(bucket.get(key,[]))})
    eligible=sum(x["status"]=="ELIGIBLE" for x in audits)
    errors=sum(x["status"]=="ERROR" for x in audits)
    report={
      "version":"stock-stop-robustness.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"universe":{"requested":88,"eligible":eligible,"excluded":sum(x["status"]=="EXCLUDED" for x in audits),"errors":errors},
      "method":{
        "strategy":"V20_R01_T01_W01_S0.40; confirmed MA10 entries and normal exits unchanged",
        "candidates":CANDIDATES,
        "chronology":"Each stock's own full history is divided into four contiguous chronological blocks; every block starts flat with capital normalized to 1.0. Indicator rows/signals are calculated using the complete past-and-current history only; no future bars are used to create signals.",
        "costStress":"Buy and sell friction are multiplied by 1.0x, 1.5x and 2.0x the prior grid's modeled costs.",
        "execution":"Stop confirmed on daily close and executed at next available open; price-limit lock handling retained from prior simulator.",
        "aggregation":"Cross-stock medians; not a pooled portfolio. Candidate list frozen before this validation; blocks/cost scenarios are diagnostics, not tuning targets.",
        "limitations":["Four blocks are chronological robustness slices, not independent market-regime labels.","User-selected universe retains survivorship bias.","Minimum commission and market impact remain approximations."]
      },
      "results":results,"stockAudit":audits,"status":"RESEARCH_ONLY"
    }
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"universe":report["universe"],
      "results":[x for x in results if x["costMultiplier"]==1.0]},ensure_ascii=False),flush=True)
    if eligible<80 or errors:
        raise RuntimeError("Robustness gate failed: require >=80 eligible stocks and zero errors")

if __name__=="__main__": main()
