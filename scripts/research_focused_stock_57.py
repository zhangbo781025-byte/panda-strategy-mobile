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
    data_audit=engine.audit_stock_research_input(stock)
    if not data_audit["passed"] or len(market)<700:
        raise RuntimeError("Focused stock research blocked by input data quality gate: "+json.dumps({
            "stockAudit":data_audit,"marketBars":len(market)
        },ensure_ascii=False))
    broad_code,broad,broad_source=engine.fetch_broad_market_index([x.get("date") for x in market])
    result=engine.optimize("个股（10类候选，5-7日持有）",items,market,broad,broad_code,False)

    # The 0.6% risk-budget mode was specified before this holdout; choose its
    # best parameters from train+validation, then use the holdout only as a gate.
    modes=result.get("positionSizingSensitivity",{}).get("bestByMode",{})
    risk_candidate=modes.get("risk006_cap15")
    if not risk_candidate:
        raise RuntimeError("Risk-budget candidate missing from sizing sensitivity")
    market_features=engine.make_market_features(market)
    broad_features=engine.make_market_features(broad)
    for day,m in market_features.items():
        b=broad_features.get(day)
        if b:
            m["broad_close"]=b["close"]
            m["broad_ma20"]=b["ma20"]
            m["broad_ma60"]=b["ma60"]
            m["broad_ma20_rising"]=b["ma20_rising"]
            m["broad_above20x2"]=b["above20x2"]
            m["broad_below20x2"]=b["below20x2"]
            m["broad_r5"]=b["r5"]
            m["broad_r20"]=b["r20"]
            m["broad_r60"]=b["r60"]
    features=engine.make_features(items)
    calendar=[engine.normalize_market_date(x.get("date")) for x in market]
    n_windows=min(engine.WINDOWS,len(calendar)//engine.WINDOW_DAYS)
    start=len(calendar)-n_windows*engine.WINDOW_DAYS
    folds=[calendar[start+i*engine.WINDOW_DAYS:start+(i+1)*engine.WINDOW_DAYS] for i in range(n_windows)]
    train_n=max(1,n_windows//2)
    val_n=max(1,(n_windows-train_n)//2)
    holdout_dates=[day for fold in folds[train_n+val_n:] for day in fold]
    base_buy_fee=engine.BUY_FEE
    stress={}
    try:
        for multiplier in (1.0,1.5,2.0):
            engine.BUY_FEE=base_buy_fee*multiplier
            run=engine.simulate(holdout_dates,features,market_features,risk_candidate["config"],engine.SELL_FEE_STOCK*multiplier)
            stress[str(multiplier)+"x"]=engine.summarize_continuous(run,holdout_dates)
    finally:
        engine.BUY_FEE=base_buy_fee
    stress_2x=stress["2.0x"]
    double_cost_pass=bool(
        stress_2x.get("returnPct",-999)>0
        and (stress_2x.get("sharpe252") or 0)>=0.5
        and (stress_2x.get("maxDrawdownPct") or 999)<=15
        and stress_2x.get("trades",0)>=20
    )
    risk_candidate["baseCostPromoted"]=bool(risk_candidate.get("promoted"))
    risk_candidate["doubleCostStress"]=stress
    risk_candidate["doubleCostPass"]=double_cost_pass
    risk_candidate["promoted"]=bool(risk_candidate["baseCostPromoted"] and double_cost_pass)
    result["selectedByTrainValidation"]=risk_candidate
    result["promoted"]=risk_candidate if risk_candidate["promoted"] else None
    result["riskBudgetCostStress"]=stress
    result["sizingSelectionRule"]="风险预算0.6%为事前固定风控约束；在risk006_cap15模式内仅按训练+验证选择参数；最终留出期只做淘汰，不参与调参。"
    result["universeBiasGatePassed"]=False
    result["status"]="PRELIMINARY_CANDIDATE_PASS_LIMITED_UNIVERSE" if risk_candidate["promoted"] else "NO_ROBUST_HOLDOUT_PASS"
    payload={
      "version":"focused-stock-5-7d-1.0",
      "generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":stock.get("asOf"),
      "inputQualityAudit":data_audit,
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
