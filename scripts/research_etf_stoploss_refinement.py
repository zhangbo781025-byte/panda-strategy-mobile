#!/usr/bin/env python3
"""Fine ETF stop-loss sweep around the current 3.5% candidate using the matched ETF config."""
import json
from pathlib import Path
import research_etf_ma10 as base
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"etf-stoploss-refinement.json"

def read(path):
    s=Path(path).read_text(encoding="utf-8")
    return json.loads(s.removesuffix("\\n"))

def main():
    src=read(ROOT/"recommendations.json")
    items=[x for x in src.get("items",[]) if x.get("adjustment")=="前复权" and len(x.get("history") or [])>=61]
    if len(items)!=44: raise RuntimeError(f"Expected all 44 adjusted ETFs, got {len(items)}")
    stock=read(ROOT/"stock-pool-data.json")
    vane=stock.get("marketVane") or []
    if len(vane)<180: raise RuntimeError("Insufficient 588110 market history")
    features,audit=base.build_features(items)
    market=base.build_market(vane)
    dates=sorted(set(d for rows in features.values() for d in rows))
    cfg={"min_amount20":25000000,"min_amount_ratio":0.9,"max_volatility":43,
      "rsi_band":None,"market":"ma10x2_ma20","score":"w_10_25_65",
      "trend_filter":"above_ma20","volume_ratio_min":1.1,"clv_min":0.55}
    # Focused comparison: fixed close-confirmed stops vs peak-close trailing stops.
    fixed_levels=[None,0.0225,0.02275,0.023,0.023125,0.02325,0.023375,0.0235,0.02375,0.024]
    trailing_levels=[0.025,0.03,0.035,0.04,0.045,0.05]
    results=[]
    for stop in fixed_levels:
        stats=base.simulate(dates,features,market,cfg,stop_pct=stop)
        results.append({"stopType":"fixed" if stop is not None else "none",
                        "stopLossPct":None if stop is None else round(stop*100,3),
                        "trailingStopPct":None,**stats})
    for trail in trailing_levels:
        stats=base.simulate(dates,features,market,cfg,trailing_pct=trail)
        results.append({"stopType":"trailing","stopLossPct":None,
                        "trailingStopPct":round(trail*100,3),**stats})
    baseline=next(x for x in results if x["stopType"]=="none")
    for x in results:
        x["drawdownImprovementPp"]=round(x["maxDrawdownPct"]-baseline["maxDrawdownPct"],2)
        x["returnChangePp"]=round(x["totalReturnPct"]-baseline["totalReturnPct"],2)
    ranked=sorted(results,key=lambda x:(x["sharpe"] if x["sharpe"] is not None else -999,x["maxDrawdownPct"]),reverse=True)
    report={"version":"etf-stoploss-refinement.3.0","dataAsOf":src.get("asOf"),
      "universe":{"requested":44,"usable":len(audit),"tradingDays":len(dates)},
      "method":"Same ETF-only best matched config from etf-ma10.8.0-stoploss; MA10x2 triggers unchanged; normal ETF costs; close-confirmed stop executes next session open. No-stop baseline included.",
      "config":cfg,"testedFixedStopsPct":[x*100 for x in fixed_levels if x is not None],"testedTrailingStopsPct":[x*100 for x in trailing_levels],"results":results,
      "rankingBySharpe":ranked,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"universe":report["universe"],"rankingBySharpe":ranked},ensure_ascii=False),flush=True)
if __name__=="__main__": main()

# Focused precision sweep updated for the 2.3% candidate region.
