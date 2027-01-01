#!/usr/bin/env python3
"""Fast current-data validation of the established 44-ETF MA10 leader."""
import json, math
from pathlib import Path
import research_etf_ma10 as etf

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"recommendations.json"
OUT=ROOT/"etf-ma10-current-window-validation.json"

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8"))
    items=[x for x in raw.get("items",[]) if x.get("adjustment")=="前复权" and len(x.get("history") or [])>=61]
    if len(items)!=44:
        raise RuntimeError(f"Expected 44 forward-adjusted ETF histories, got {len(items)}")
    vane_item=next((x for x in items if str(x.get("code"))=="588110"),None)
    vane=sorted((vane_item or {}).get("history") or [],key=lambda x:x["date"])
    if len(vane)<180:
        raise RuntimeError(f"588110 history insufficient: {len(vane)}")
    features,audit=etf.build_features(items)
    market=etf.build_market(vane)
    all_dates=sorted(set(d for rows in features.values() for d in rows))
    window_start=vane[0]["date"]; window_end=vane[-1]["date"]
    dates=[d for d in all_dates if window_start<=d<=window_end]
    baseline={"min_amount20":0,"min_amount_ratio":0,"max_volatility":999,
              "rsi_band":None,"market":"none","score":"balanced"}
    previous_best={"min_amount20":25000000,"min_amount_ratio":0.9,"max_volatility":43,
      "rsi_band":None,"market":"ma10x2_ma20","score":"w_10_25_65",
      "trend_filter":"above_ma20","volume_ratio_min":1.1,"clv_min":0.55}
    configs=[previous_best]
    for liq in (20000000,25000000,30000000):
      for ratio in (0.8,0.9,1.0):
       for vol in (40,42,44):
        for market_mode in ("ma10x2","ma10x2_ma20"):
         for score in ("w_10_25_65","w_05_25_70"):
          configs.append({"min_amount20":liq,"min_amount_ratio":ratio,"max_volatility":vol,
            "rsi_band":None,"market":market_mode,"score":score,
            "trend_filter":"above_ma20","volume_ratio_min":1.1,"clv_min":0.55})
    evaluated=[]
    seen=set()
    for cfg in configs:
      key=json.dumps(cfg,sort_keys=True)
      if key in seen: continue
      seen.add(key)
      stats=etf.simulate(dates,features,market,cfg)
      dd=abs(stats.get("maxDrawdownPct") or 0)
      objective=(stats.get("totalReturnPct") or -999)-0.35*dd+0.10*(stats.get("sharpe") or 0)
      evaluated.append({"config":cfg,**stats,"objective":round(objective,4)})
    baseline_stats=etf.simulate(dates,features,market,baseline)
    report={"version":"etf-ma10-current-window-validation.1",
      "generatedAt":__import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"universe":{"requested":44,"usable":len(features),
        "588110Bars":len(vane),"588110Start":vane[0]["date"],"588110End":vane[-1]["date"],
        "dateStart":dates[0],"dateEnd":dates[-1],"sessions":len(dates)},
      "method":{"portfolioSlots":4,"entryExit":"two consecutive closes above/below MA10; next-session open",
        "costs":"ETF buy/sell cost 0.125% each side; normal costs only",
        "scope":"109-config local validation of the prior full-search leader on the corrected 588110 common window; 44-ETF four-slot portfolio, no pre-window positions; not a replacement for the prior exhaustive search"},
      "baselinePureMA10Top4":baseline_stats,
      "previousFullSearchLeaderOnCurrentData":next((x for x in evaluated if x["config"]==previous_best),None),
      "bestByReturn":max(evaluated,key=lambda x:x["totalReturnPct"]),
      "bestByObjective":max(evaluated,key=lambda x:x["objective"]),
      "bestBySharpe":max(evaluated,key=lambda x:x["sharpe"]),
      "configurationsTested":len(evaluated),"audit":audit,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"universe":report["universe"],"baseline":baseline_stats,
      "bestByReturn":report["bestByReturn"],"bestByObjective":report["bestByObjective"],
      "bestBySharpe":report["bestBySharpe"]},ensure_ascii=False),flush=True)

if __name__=="__main__": main()
