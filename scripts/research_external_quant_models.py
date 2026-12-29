#!/usr/bin/env python3
"""External-model adapter: Qlib-inspired price/volume factors + LightGBM.
Uses only point-in-time OHLCV features and a fixed train/validation/final-holdout split.
This is a local adapter inspired by Qlib's Alpha158 workflow, not a claim of reproducing
Qlib's official Alpha158 dataset or benchmark.
"""
import json, math, statistics, sys
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from xgboost import XGBRegressor
from catboost import CatBoostRegressor

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "stock-pool-data.json"
OUT = ROOT / "external-model-research.json"
HORIZON = 5
TOP_K = 4
BUY_COST = 0.00125
SELL_COST = 0.00175
MIN_HISTORY = 180


def mean(xs):
    return float(np.mean(xs)) if xs else None


def max_drawdown(returns):
    equity, peak, worst = 1.0, 1.0, 0.0
    for r in returns:
        equity *= 1.0 + r
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1.0)
    return worst * 100.0


def make_features(bars, i):
    # All inputs end at signal close i; no future values enter the feature vector.
    c = np.asarray([float(x["close"]) for x in bars[:i+1]], dtype=float)
    o = np.asarray([float(x.get("open") or x["close"]) for x in bars[:i+1]], dtype=float)
    h = np.asarray([float(x.get("high") or x["close"]) for x in bars[:i+1]], dtype=float)
    l = np.asarray([float(x.get("low") or x["close"]) for x in bars[:i+1]], dtype=float)
    v = np.asarray([float(x.get("volume") or 0) for x in bars[:i+1]], dtype=float)
    a = np.asarray([float(x.get("amount") or 0) for x in bars[:i+1]], dtype=float)
    if len(c) < MIN_HISTORY or np.any(c[-61:] <= 0):
        return None
    r = c[1:] / c[:-1] - 1.0
    f = {}
    for n in (1, 2, 3, 5, 10, 20, 40, 60, 120):
        f[f"ROC{n}"] = c[-1] / c[-1-n] - 1.0 if len(c) > n else 0.0
    for n in (5, 10, 20, 60, 120):
        f[f"MA{n}"] = c[-1] / np.mean(c[-n:]) - 1.0
    for n in (5, 10, 20, 60):
        rr = r[-n:]
        f[f"STD{n}"] = float(np.std(rr, ddof=0))
        f[f"SUM{n}"] = float(np.sum(rr))
        f[f"MAX{n}"] = float(np.max(c[-n:]) / c[-1] - 1.0)
        f[f"MIN{n}"] = float(np.min(c[-n:]) / c[-1] - 1.0)
        f[f"VMA{n}"] = float(np.mean(v[-n:]) / (np.mean(v[-min(60,len(v)):]) + 1e-12))
        f[f"AMOUNT{n}"] = float(np.mean(a[-n:]) / (np.mean(a[-min(60,len(a)):]) + 1e-12))
    day_range = np.maximum(h[-14:] - l[-14:], 1e-12)
    prev = c[-15:-1]
    tr = np.maximum(day_range, np.maximum(np.abs(h[-14:] - prev), np.abs(l[-14:] - prev)))
    f["ATR14"] = float(np.mean(tr) / c[-1])
    delta = np.diff(c[-15:])
    gains, losses = np.maximum(delta, 0), np.maximum(-delta, 0)
    f["RSI14"] = float(np.sum(gains) / (np.sum(gains) + np.sum(losses) + 1e-12))
    f["RSI2"] = float(np.sum(np.maximum(np.diff(c[-3:]), 0)) /
                      (np.sum(np.abs(np.diff(c[-3:]))) + 1e-12))
    f["K_BODY"] = float((c[-1] - o[-1]) / (h[-1] - l[-1] + 1e-12))
    f["K_UPPER"] = float((h[-1] - max(c[-1], o[-1])) / (h[-1] - l[-1] + 1e-12))
    f["K_LOWER"] = float((min(c[-1], o[-1]) - l[-1]) / (h[-1] - l[-1] + 1e-12))
    f["RANGE20_POS"] = float((c[-1] - np.min(l[-20:])) /
                              (np.max(h[-20:]) - np.min(l[-20:]) + 1e-12))
    f["RANGE60_POS"] = float((c[-1] - np.min(l[-60:])) /
                              (np.max(h[-60:]) - np.min(l[-60:]) + 1e-12))
    return f


def collect_panel(data):
    rows = []
    all_dates = set()
    for item in data.get("items", []):
        if item.get("type") != "stock":
            continue
        bars = sorted(item.get("history") or [], key=lambda x: str(x.get("date", "")))
        if len(bars) < MIN_HISTORY + HORIZON + 2:
            continue
        dates = [str(x["date"])[:10] for x in bars]
        all_dates.update(dates)
        for i in range(MIN_HISTORY, len(bars) - HORIZON):
            feat = make_features(bars, i)
            if feat is None:
                continue
            entry = float(bars[i+1].get("open") or bars[i+1]["close"])
            exit_price = float(bars[i+HORIZON].get("close") or 0)
            if entry <= 0 or exit_price <= 0:
                continue
            feat.update({
                "date": dates[i], "code": str(item.get("code")),
                "name": str(item.get("name") or ""),
                "target": exit_price / entry - 1.0,
                "entry": entry, "exit": exit_price,
                "entry_date": dates[i+1], "exit_date": dates[i+HORIZON]
            })
            rows.append(feat)
    calendar = sorted(all_dates)
    return pd.DataFrame(rows), calendar


def evaluate_period(frame, model, feature_cols, start, end, label):
    part = frame[(frame.date >= start) & (frame.date <= end)].copy()
    if part.empty:
        return {"period": label, "samples": 0, "status": "INSUFFICIENT_DATA"}
    part["prediction"] = model.predict(part[feature_cols])
    daily_ic = []
    for _, group in part.groupby("date"):
        if len(group) >= 10 and group.prediction.nunique() > 1 and group.target.nunique() > 1:
            daily_ic.append(group.prediction.corr(group.target, method="spearman"))
    dates = sorted(part.date.unique())
    # Non-overlapping 5-session portfolios. The signal is formed after close;
    # the return uses next-session open to the fifth-session close.
    selected_returns = []
    picks = []
    for offset in range(0, len(dates), HORIZON):
        day = dates[offset]
        group = part[part.date == day].sort_values("prediction", ascending=False).head(TOP_K)
        if len(group) < TOP_K:
            continue
        net = (1.0 - BUY_COST) * (1.0 - SELL_COST)
        basket = []
        for _, row in group.iterrows():
            gross = float(row.exit) / float(row.entry)
            net_return = gross * net - 1.0
            basket.append(net_return)
            picks.append({"signalDate": day, "code": row.code, "name": row["name"],
                          "prediction": float(row.prediction), "grossReturnPct": (gross-1)*100,
                          "netReturnPct": net_return*100, "entryDate": row.entry_date,
                          "exitDate": row.exit_date})
        selected_returns.append(float(np.mean(basket)))
    equity = float(np.prod([1.0 + x for x in selected_returns])) if selected_returns else 1.0
    annualized = ((equity ** (252.0 / (HORIZON * len(selected_returns)))) - 1.0) * 100 if selected_returns and equity > 0 else None
    sharpe = (mean(selected_returns) / (float(np.std(selected_returns, ddof=1)) + 1e-12) * math.sqrt(252.0/HORIZON)) if len(selected_returns) > 1 else None
    return {
        "period": label, "start": start, "end": end, "samples": int(len(part)),
        "rebalancePeriods": len(selected_returns), "trades": len(picks),
        "returnPct": (equity-1.0)*100, "annualizedPct": annualized,
        "maxDrawdownPct": max_drawdown(selected_returns),
        "sharpe": sharpe, "meanDailyCrossSectionalRankIC": mean(daily_ic),
        "winRatePct": float(np.mean([x["netReturnPct"] > 0 for x in picks])*100) if picks else None,
        "topPicks": picks[:80]
    }


def main():
    if not DATA.exists():
        raise SystemExit("stock-pool-data.json missing")
    data = json.loads(DATA.read_text(encoding="utf-8"))
    if not data.get("items"):
        raise SystemExit("stock-pool-data.json has no stock items")
    panel, calendar = collect_panel(data)
    if panel.empty or len(calendar) < 500:
        raise SystemExit("insufficient panel history")
    # Chronological splits. Keep a 5-session embargo at each boundary so labels
    # cannot leak across train/validation/final-holdout.
    n = len(calendar)
    train_end = calendar[int(n*0.65)]
    valid_end = calendar[int(n*0.82)]
    train = panel[(panel.date < train_end) &
                  (panel.exit_date < train_end)].copy()
    valid = panel[(panel.date > train_end) &
                  (panel.date < valid_end) &
                  (panel.exit_date < valid_end)].copy()
    holdout = panel[(panel.date > valid_end)].copy()
    feature_cols = [c for c in panel.columns if c not in {
        "date","code","name","target","entry","exit","entry_date","exit_date"
    }]
    train = train.replace([np.inf, -np.inf], np.nan).dropna(subset=feature_cols + ["target"])
    valid = valid.replace([np.inf, -np.inf], np.nan).dropna(subset=feature_cols + ["target"])
    holdout = holdout.replace([np.inf, -np.inf], np.nan).dropna(subset=feature_cols + ["target"])
    if len(train) < 5000 or len(valid) < 500 or len(holdout) < 500:
        raise SystemExit(f"insufficient split rows train={len(train)} valid={len(valid)} holdout={len(holdout)}")
    model_specs = {
        "Qlib-style LightGBM": LGBMRegressor(
            objective="regression", n_estimators=350, learning_rate=0.025,
            num_leaves=15, max_depth=5, min_child_samples=100,
            subsample=0.8, colsample_bytree=0.8, reg_lambda=8.0,
            random_state=42, n_jobs=2, verbosity=-1
        ),
        "Qlib model-zoo XGBoost": XGBRegressor(
            objective="reg:squarederror", n_estimators=350, learning_rate=0.025,
            max_depth=4, min_child_weight=80, subsample=0.8,
            colsample_bytree=0.8, reg_lambda=8.0, random_state=42,
            n_jobs=2, tree_method="hist", verbosity=0
        ),
        "Qlib model-zoo CatBoost": CatBoostRegressor(
            loss_function="RMSE", iterations=350, learning_rate=0.025,
            depth=5, l2_leaf_reg=8.0, random_seed=42,
            thread_count=2, verbose=False, allow_writing_files=False
        )
    }
    model_results = []
    importance = []
    for model_name, model in model_specs.items():
        model.fit(train[feature_cols], train.target)
        valid_result = evaluate_period(valid, model, feature_cols, valid.date.min(), valid.date.max(), "validation")
        holdout_result = evaluate_period(holdout, model, feature_cols, holdout.date.min(), holdout.date.max(), "final_holdout")
        item = {"model": model_name, "validation": valid_result, "finalHoldout": holdout_result,
                "status": "RESEARCH_ONLY_NOT_PROMOTED"}
        model_results.append(item)
        if model_name == "Qlib-style LightGBM":
            gains = model.booster_.feature_importance(importance_type="gain")
            importance = sorted(
                [{"feature": name, "gain": float(value)} for name, value in zip(feature_cols, gains)],
                key=lambda x: x["gain"], reverse=True
            )
    result = {
        "version": "external-model-1.1.0",
        "generatedAt": pd.Timestamp.utcnow().isoformat(),
        "dataAsOf": data.get("asOf"),
        "dataVersion": data.get("version"),
        "sourceTool": "Qlib model-zoo methodology; local LightGBM, XGBoost and CatBoost estimators",
        "models": ["Qlib-style LightGBM", "Qlib model-zoo XGBoost", "Qlib model-zoo CatBoost"],
        "model": "Alpha158-inspired OHLCV feature subset; same chronological split and portfolio simulator for all three models",
        "importantQualification": "This is not the official Qlib Alpha158 feature implementation or official Qlib benchmark. It is a reproducible local adapter using the available daily OHLCV panel.",
        "universeCount": int(panel.code.nunique()),
        "calendarDays": n,
        "split": {"trainEnd": train_end, "validationEnd": valid_end,
                  "trainRows": int(len(train)), "validationRows": int(len(valid)),
                  "finalHoldoutRows": int(len(holdout)), "horizonSessions": HORIZON},
        "execution": {"signal": "after close", "entry": "next session open",
                      "exit": "5th session close", "topK": TOP_K,
                      "buyCost": BUY_COST, "sellCost": SELL_COST,
                      "position": "equal weight; non-overlapping 5-session cohorts"},
        "modelComparisons": model_results,
        "topFeatureImportance": importance[:25],
        "dataLimitations": [
            "Current surviving-stock universe only; historical delisted/ST constituents are not reconstructed.",
            "No complete point-in-time universe, historical ST flags, suspensions, limit-up/down fill simulation or market-impact model.",
            "Feature set is an Alpha158-inspired subset, not a full official Alpha158 implementation.",
            "No final promotion decision is permitted from this single model run; require repeated walk-forward folds, cost stress and regime tests."
        ],
        "status": "RESEARCH_ONLY_NOT_PROMOTED"
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("version","dataAsOf","universeCount","split","modelComparisons","status")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
