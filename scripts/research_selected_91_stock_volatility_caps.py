#!/usr/bin/env python3
"""Calibrated stock volatility caps (annualized historical volatility, percentage points)."""
import json
from pathlib import Path
import research_selected_91_risk_controls as risk
import research_selected_91_stoploss as study
import research_strategy_families as engine
ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-stock-volatility-caps.json"

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8").removesuffix("\\n"))
    market=risk.market_states(raw.get("marketVane") or [])
    base=risk.BASE_FILTER
    configs={"V20原筛选":lambda x:base(x)}
    for cap in (25,30,35,40,45,50,60):
        configs[f"V20+年化波动率<={cap}%"]=lambda x,cap=cap:base(x) and x.get("volatility") is not None and x["volatility"]<=cap
    for cap in (35,40,45,50):
        configs[f"V20+个股趋势+波动率<={cap}%"]=lambda x,cap=cap:base(x) and x.get("trend_bull",False) and x.get("volatility") is not None and x["volatility"]<=cap
        configs[f"V20+588110牛市+波动率<={cap}%"]=lambda x,cap=cap:base(x) and x.get("market_bull",False) and x.get("volatility") is not None and x["volatility"]<=cap
    cached=[]
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    for item in items:
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260: continue
        rows,_,_=study.build_rows(bars)
        for row in rows: row.update(market.get(row["date"],{}))
        cached.append((str(item["code"]),item.get("name"),rows))
    results={}
    for label,filt in configs.items():
        records=[{"code":code,"name":name,"metrics":risk.simulate(rows,code,filt,.07)} for code,name,rows in cached]
        results[label]=risk.summary(records)
    ranked=sorted(results.items(),key=lambda kv:((kv[1].get("medianSharpe") if kv[1].get("medianSharpe") is not None else -999),(kv[1].get("medianMaxDrawdownPct") if kv[1].get("medianMaxDrawdownPct") is not None else -999)),reverse=True)
    report={"version":"selected-91-stock-volatility-caps.1.0","dataAsOf":raw.get("asOf"),
      "universe":{"requested":len(items),"eligible":len(cached),"excluded":len(items)-len(cached)},
      "method":"Volatility is 20-session standard deviation annualized in percentage points. Compare realistic caps (25%-60%) using identical V20 MA10x2 entry and 7% intraday trailing stop. Per-stock medians, not combined portfolio returns.",
      "results":results,"ranking":ranked,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"universe":report["universe"],"ranking":ranked},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
