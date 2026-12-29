#!/usr/bin/env python3
"""Focused 5-7 session stock-strategy refinement using the common Panda simulator."""
import datetime as dt
import json
from pathlib import Path
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"focused-stock-57-research.json"
SHORTLIST=(
    "residual", "trend", "high52_momentum", "dual_momentum",
    "momentum_skip5", "relative_strength_trend", "volatility_breakout",
    "qc_momentum_volume", "ma_crossover", "breakout"
)

def main():
    engine.self_test()
    engine.FAMILIES=SHORTLIST
    engine.HOLD_PERIODS=(5,7)
    stock=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
    items=stock.get("items") or []
    market=stock.get("marketVane") or []
    if len(items)<50 or len(market)<700:
        raise RuntimeError("Insufficient stock universe or market history")
    broad_code,broad,broad_source=engine.fetch_broad_market_index([x.get("date") for x in market])
    result=engine.optimize("个股（10类候选，5-7日持有）",items,market,broad,broad_code,False)
    payload={
      "version":"focused-stock-5-7d-1.0",
      "generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":stock.get("asOf"),
      "universeCount":len(items),
      "families":list(SHORTLIST),
      "holdPeriods":list(engine.HOLD_PERIODS),
      "configsTested":result.get("configsTested"),
      "marketData":{"indexCode":broad_code,"source":broad_source,"bars":len(broad)},
      "selectionRule":"shortlist fixed from prior training/validation family averages; all parameter selection uses training+validation only; final holdout is a sealed rejection check",
      "result":result,
      "status":result.get("status","NO_ROBUST_HOLDOUT_PASS"),
      "limitations":["91-stock current candidate universe; historical delisted/ST constituents not reconstructed","No full point-in-time constituent universe","Backtest simulator models next-open fills, T+1 and costs but cannot fully reproduce all historical limit-up/limit-down queues and market impact","This research output is not a live trading recommendation"]
    }
    OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({
      "version":payload["version"],"configsTested":payload["configsTested"],
      "prequalifiedCount":result.get("prequalifiedCount"),
      "selected":(result.get("selectedByTrainValidation") or {}).get("config"),
      "status":payload["status"]
    },ensure_ascii=False,indent=2))

if __name__=="__main__": main()
