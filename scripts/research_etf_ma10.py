#!/usr/bin/env python3
# 2026-12-30 rerun: execute complete ETF-specific refinement grids on current committed pool data.
"""Independent ETF MA10 dual-confirmation Top4 research.
All entries/exits are generated only by two consecutive closes relative to MA10.
ETF-specific auxiliary filters only qualify/rank confirmed entries.
"""
import datetime as dt
import json
import math
import statistics
from pathlib import Path

BUY_COST = 0.00125  # 0.025% commission + 0.10% slippage; no stamp duty
SELL_COST = 0.00125
MAX_POSITIONS = 4
OUT = Path("etf-ma10-optimization.json")


def mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def rsi14(closes, i):
    if i < 14:
        return None
    gains, losses = [], []
    for j in range(i - 13, i + 1):
        delta = closes[j] - closes[j - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    ag, al = mean(gains), mean(losses)
    if al == 0:
        return 100.0 if ag > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def build_features(items):
    result = {}
    audit = []
    for item in items:
        bars = sorted(item.get("history") or [], key=lambda x: x["date"])
        closes = [float(x["close"]) for x in bars]
        rows = {}
        for i, bar in enumerate(bars):
            if i < 60:
                continue
            def ret(n):
                return (closes[i] / closes[i-n] - 1.0) * 100 if closes[i-n] > 0 else None
            ma10 = mean(closes[i-9:i+1])
            prev_ma10 = mean(closes[i-10:i]) if i >= 10 else None
            ma20 = mean(closes[i-19:i+1])
            ma60 = mean(closes[i-59:i+1])
            prior_amounts = [float(bars[j].get("amount") or 0) for j in range(i-20, i)]
            prior_volumes = [float(bars[j].get("volume") or 0) for j in range(i-20, i)]
            amount20 = mean([x for x in prior_amounts if x > 0]) if any(x > 0 for x in prior_amounts) else None
            volume20 = mean([x for x in prior_volumes if x > 0]) if any(x > 0 for x in prior_volumes) else None
            amount = float(bar.get("amount") or 0)
            volume = float(bar.get("volume") or 0)
            daily = [(closes[j] / closes[j-1] - 1.0) for j in range(i-19, i+1) if closes[j-1] > 0]
            vol = statistics.pstdev(daily) * math.sqrt(250) * 100 if len(daily) > 1 else None
            rows[bar["date"]] = {
                "date": bar["date"], "bar": bar, "close": closes[i],
                "ma10": ma10, "prev_ma10": prev_ma10,
                "above10x2": closes[i] > ma10 and closes[i-1] > prev_ma10,
                "below10x2": closes[i] < ma10 and closes[i-1] < prev_ma10,
                "ma20": ma20, "ma60": ma60,
                "rsi": rsi14(closes, i),
                "r5": ret(5), "r10": ret(10), "r20": ret(20),
                "amount20": amount20,
                "amount_ratio": amount / amount20 if amount20 and amount20 > 0 and amount > 0 else None,
                "volume_ratio": volume / volume20 if volume20 and volume20 > 0 and volume > 0 else None,
                "volatility": vol,
                "clv": ((closes[i] - float(bar.get("low") or closes[i])) / (float(bar.get("high") or closes[i]) - float(bar.get("low") or closes[i]))) if float(bar.get("high") or closes[i]) > float(bar.get("low") or closes[i]) else None
            }
        result[str(item["code"])] = rows
        audit.append({"code": str(item["code"]), "name": item.get("name"), "bars": len(bars),
                      "usableFeatureDays": len(rows), "first": bars[0]["date"] if bars else None,
                      "last": bars[-1]["date"] if bars else None})
    return result, audit


def build_market(bars):
    closes = [float(x["close"]) for x in bars]
    out = {}
    for i, bar in enumerate(bars):
        if i < 20:
            continue
        ma10 = mean(closes[i-9:i+1])
        prev_ma10 = mean(closes[i-10:i])
        ma20 = mean(closes[i-19:i+1])
        out[bar["date"]] = {
            "above10x2": closes[i] > ma10 and closes[i-1] > prev_ma10,
            "close": closes[i], "ma20": ma20
        }
    return out


def market_allowed(m, mode):
    if mode == "none":
        return True
    if not m:
        return False
    if mode == "ma10x2":
        return m["above10x2"]
    return m["above10x2"] and m["close"] > m["ma20"]


def passes(f, cfg):
    if not f or not f["above10x2"]:
        return False
    if f["amount20"] is None or f["amount20"] < cfg["min_amount20"]:
        return False
    if f["amount_ratio"] is None or f["amount_ratio"] < cfg["min_amount_ratio"]:
        return False
    if f["volatility"] is None or f["volatility"] > cfg["max_volatility"]:
        return False
    if cfg["rsi_band"] and (f["rsi"] is None or not cfg["rsi_band"][0] <= f["rsi"] <= cfg["rsi_band"][1]):
        return False
    volume_ratio_min = cfg.get("volume_ratio_min")
    if volume_ratio_min is not None and (f["volume_ratio"] is None or f["volume_ratio"] < volume_ratio_min):
        return False
    clv_min = cfg.get("clv_min")
    if clv_min is not None and (f["clv"] is None or f["clv"] < clv_min):
        return False
    trend_filter = cfg.get("trend_filter", "none")
    if trend_filter == "above_ma20" and not (f["close"] > f["ma20"]):
        return False
    if trend_filter == "ma20_above_ma60" and not (f["ma20"] > f["ma60"]):
        return False
    if trend_filter == "above_ma20_and_ma60" and not (f["close"] > f["ma20"] and f["ma20"] > f["ma60"]):
        return False
    return True


def rank_score(f, mode):
    if mode == "fast":
        return .50 * f["r5"] + .30 * f["r10"] + .20 * f["r20"]
    if mode == "slow":
        return .10 * f["r5"] + .30 * f["r10"] + .60 * f["r20"]
    if mode == "trend_fast":
        return .45 * f["r5"] + .35 * f["r10"] + .20 * f["r20"] + (1.0 if f["close"] > f["ma20"] else 0) + (1.0 if f["ma20"] > f["ma60"] else 0)
    if mode == "trend_slow":
        return .10 * f["r5"] + .25 * f["r10"] + .65 * f["r20"] + (1.0 if f["close"] > f["ma20"] else 0) + (1.0 if f["ma20"] > f["ma60"] else 0)
    weight_modes = {
        "w_10_30_60": (.10, .30, .60),
        "w_10_25_65": (.10, .25, .65),
        "w_15_25_60": (.15, .25, .60),
        "w_05_30_65": (.05, .30, .65),
        "w_15_30_55": (.15, .30, .55),
        "w_20_30_50": (.20, .30, .50),
        "w_05_25_70": (.05, .25, .70)
    }
    if mode in weight_modes:
        a, b, c = weight_modes[mode]
        return a * f["r5"] + b * f["r10"] + c * f["r20"]
    return .25 * f["r5"] + .50 * f["r10"] + .25 * f["r20"]


def simulate(dates, features, market, cfg, stop_pct=None, trailing_pct=None):
    cash = 1.0
    positions = {}
    pending_sells = set()
    pending_stops = set()
    stop_exits = 0
    pending_buys = []
    peak = 1.0
    max_dd = 0.0
    equity_curve = []
    trade_returns = []

    def sell(code, pos, price):
        nonlocal cash, stop_exits
        cash += pos["shares"] * price * (1 - SELL_COST)
        trade_returns.append(price / pos["entry"] * (1 - BUY_COST) * (1 - SELL_COST) - 1)
        positions.pop(code, None)
        pending_sells.discard(code)
        if code in pending_stops:
            stop_exits += 1
            pending_stops.discard(code)

    for day in dates:
        today = {code: rows.get(day) for code, rows in features.items()}
        # Execute yesterday's MA10 sell signals at today's open.
        for code in list(pending_sells):
            pos, f = positions.get(code), today.get(code)
            if pos and f:
                op = float(f["bar"].get("open") or 0)
                if op > 0:
                    sell(code, pos, op)
        # Execute yesterday's confirmed buy candidates at today's open.
        for code in pending_buys:
            if code in positions or len(positions) >= MAX_POSITIONS:
                continue
            f = today.get(code)
            if not f:
                continue
            op = float(f["bar"].get("open") or 0)
            if op <= 0 or cash <= 0:
                continue
            equity_open = cash + sum(p["shares"] * p["last_close"] for p in positions.values())
            budget = min(cash, equity_open / MAX_POSITIONS)
            shares = budget * (1 - BUY_COST) / op
            cash -= budget
            positions[code] = {"shares": shares, "entry": op, "last_close": op, "peak_close": op}
        pending_buys = []

        # Mark to close and queue only two-day MA10 sell signals.
        for code, pos in list(positions.items()):
            f = today.get(code)
            if not f:
                continue
            pos["last_close"] = f["close"]
            if f["below10x2"]:
                pending_sells.add(code)
            fixed_hit = stop_pct is not None and f["close"] <= pos["entry"] * (1 - stop_pct)
            trailing_hit = trailing_pct is not None and f["close"] <= pos["peak_close"] * (1 - trailing_pct)
            if fixed_hit or trailing_hit:
                pending_sells.add(code)
                pending_stops.add(code)
            pos["peak_close"] = max(pos["peak_close"], f["close"])

        equity = cash + sum(p["shares"] * p["last_close"] for p in positions.values())
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak if peak else 0.0)
        equity_curve.append(equity)

        m = market.get(day)
        if market_allowed(m, cfg["market"]):
            planned = len([c for c in pending_sells if c in positions])
            slots = min(MAX_POSITIONS, MAX_POSITIONS - len(positions) + planned)
            if slots > 0:
                candidates = []
                for code, rows in features.items():
                    if code in positions:
                        continue
                    f = rows.get(day)
                    if passes(f, cfg):
                        candidates.append((rank_score(f, cfg["score"]), code))
                candidates.sort(reverse=True)
                pending_buys = [code for _, code in candidates[:slots]]

    # Close residual holdings at final available close for consistent full-period accounting.
    for code, pos in list(positions.items()):
        sell(code, pos, pos["last_close"])
    total_return = (cash - 1.0) * 100
    daily_returns = [(equity_curve[i] / equity_curve[i-1] - 1) for i in range(1, len(equity_curve)) if equity_curve[i-1] > 0]
    sharpe = (mean(daily_returns) / statistics.pstdev(daily_returns) * math.sqrt(250)) if len(daily_returns) > 2 and statistics.pstdev(daily_returns) > 0 else None
    annualized = ((cash ** (250 / max(1, len(dates))) - 1) * 100) if cash > 0 else -100.0
    return {
        "totalReturnPct": round(total_return, 2),
        "annualizedReturnPct": round(annualized, 2),
        "maxDrawdownPct": round(-max_dd * 100, 2),
        "sharpe": round(sharpe, 3) if sharpe is not None else None,
        "trades": len(trade_returns),
        "winRatePct": round(sum(x > 0 for x in trade_returns) / len(trade_returns) * 100, 2) if trade_returns else None,
        "positiveTrades": sum(x > 0 for x in trade_returns),
        "stopLossExecutions": stop_exits,
        "equityEnd": round(cash, 6)
    }


def read_json_compat(path):
    raw = Path(path).read_text(encoding="utf-8")
    if raw.endswith("\\n"):
        raw = raw[:-2]
    return json.loads(raw)


def main():
    source = read_json_compat("recommendations.json")
    items = [x for x in source.get("items", []) if x.get("adjustment") == "前复权" and len(x.get("history") or []) >= 61]
    if len(items) < 30:
        raise RuntimeError(f"Adjusted ETF histories insufficient: {len(items)}")
    vane_item = next((x for x in items if str(x.get("code")) == "588110"), None)
    vane = (vane_item or {}).get("history") or []
    if len(vane) < 180:
        raise RuntimeError(f"588110 adjusted ETF history insufficient: {len(vane)}")
    vane = sorted(vane, key=lambda x: x["date"])
    features, audit = build_features(items)
    market = build_market(vane)
    all_dates = sorted(set(d for rows in features.values() for d in rows))
    window_start, window_end = vane[0]["date"], vane[-1]["date"]
    dates = [d for d in all_dates if window_start <= d <= window_end]
    if len(dates) < 180:
        raise RuntimeError("Common ETF date coverage insufficient")
    # Keep the common current 44-ETF universe and use all available historical bars.
    baseline = {"min_amount20": 0, "min_amount_ratio": 0, "max_volatility": 999,
                "rsi_band": None, "market": "none", "score": "balanced"}
    configs = []
    # Fine refinement around both the balanced-objective leader and the return/Sharpe leader.
    # Expand liquidity and amount-ratio boundaries while keeping the ETF-only factor architecture.
    for liq in (10_000_000, 30_000_000, 100_000_000, 300_000_000, 500_000_000):
        for amount_ratio in (0.4, 0.5, 0.7, 0.9):
            for vol_cap in (35, 45, 55):
                for market_mode in ("none", "ma10x2", "ma10x2_ma20"):
                    for rsi_band in (None, [45, 75], [48, 70], [50, 70]):
                        for score_mode in ("fast", "balanced", "slow"):
                            configs.append({
                                "min_amount20": liq, "min_amount_ratio": amount_ratio,
                                "max_volatility": vol_cap, "rsi_band": rsi_band,
                                "market": market_mode, "score": score_mode
                            })
    baseline_result = simulate(dates, features, market, baseline)
    evaluated = []
    for i, cfg in enumerate(configs, 1):
        stats = simulate(dates, features, market, cfg)
        dd = abs(stats["maxDrawdownPct"] or 0)
        objective = (stats["totalReturnPct"] or -999) - 0.35 * dd + 0.10 * (stats["sharpe"] or 0)
        evaluated.append({"config": cfg, **stats, "objective": round(objective, 4)})
        if i % 100 == 0:
            print(f"Evaluated {i}/{len(configs)} ETF configurations", flush=True)
    # Second-stage local refinement around the two leaders from the broad grid.
    # This keeps the ETF-specific MA10 trigger unchanged and searches only entry filters/ranking.
    fine_configs = []
    broad_seen = {json.dumps(cfg, sort_keys=True) for cfg in configs}
    fine_seen = set()
    for liq in (10_000_000, 100_000_000, 300_000_000):
        for amount_ratio in (0.5, 0.8, 1.0):
            for vol_cap in (40, 50, 60):
                for rsi_band in (None, [45, 75]):
                    for market_mode in ("ma10x2", "ma10x2_ma20"):
                        for score_mode in ("fast", "slow"):
                            cfg = {"min_amount20": liq, "min_amount_ratio": amount_ratio,
                                   "max_volatility": vol_cap, "rsi_band": rsi_band,
                                   "market": market_mode, "score": score_mode}
                            key = json.dumps(cfg, sort_keys=True)
                            if key not in fine_seen and key not in broad_seen:
                                fine_seen.add(key)
                                fine_configs.append(cfg)
    fine_evaluated = []
    for i, cfg in enumerate(fine_configs, 1):
        stats = simulate(dates, features, market, cfg)
        dd = abs(stats["maxDrawdownPct"] or 0)
        objective = (stats["totalReturnPct"] or -999) - 0.35 * dd + 0.10 * (stats["sharpe"] or 0)
        fine_evaluated.append({"config": cfg, **stats, "objective": round(objective, 4)})
        if i % 100 == 0:
            print(f"Fine-refined {i}/{len(fine_configs)} ETF configurations", flush=True)
    evaluated.extend(fine_evaluated)
    # Final precision grid around both the high-return/Sharpe leader and the lower-drawdown branch.
    # ETF-only factors and MA10x2 entry confirmation remain unchanged.
    precision_configs=[]
    precision_seen=set()
    for liq in (10_000_000, 20_000_000, 50_000_000, 300_000_000, 500_000_000):
        for amount_ratio in (0.4, 0.5, 0.7, 0.9, 1.0):
            for vol_cap in (35, 38, 40, 42, 45):
                for market_mode in ("ma10x2", "ma10x2_ma20"):
                    for rsi_band in (None, [45, 75]):
                        for score_mode in ("slow", "balanced", "fast"):
                            cfg={"min_amount20":liq,"min_amount_ratio":amount_ratio,
                                 "max_volatility":vol_cap,"rsi_band":rsi_band,
                                 "market":market_mode,"score":score_mode}
                            key=json.dumps(cfg,sort_keys=True)
                            if key not in precision_seen:
                                precision_seen.add(key)
                                precision_configs.append(cfg)
    precision_evaluated=[]
    for i,cfg in enumerate(precision_configs,1):
        stats=simulate(dates,features,market,cfg)
        dd=abs(stats["maxDrawdownPct"] or 0)
        objective=(stats["totalReturnPct"] or -999)-0.35*dd+0.10*(stats["sharpe"] or 0)
        precision_evaluated.append({"config":cfg,**stats,"objective":round(objective,4)})
        if i%150==0:
            print(f"Precision-refined {i}/{len(precision_configs)} ETF configurations",flush=True)
    evaluated.extend(precision_evaluated)

    # V3.1: focused local refinement around the strongest V3.0 configuration.
    # Keep MA10x2 as the only entry trigger; refine liquidity, amount-ratio and volatility boundaries.
    local_configs=[]
    local_seen=set()
    for liq in (10_000_000, 15_000_000, 20_000_000, 25_000_000, 30_000_000):
        for amount_ratio in (0.8, 0.9, 1.0, 1.1, 1.2):
            for vol_cap in (38, 39, 40, 41, 42):
                for market_mode in ("ma10x2", "ma10x2_ma20"):
                    for score_mode in ("slow", "balanced", "fast"):
                        cfg={"min_amount20":liq,"min_amount_ratio":amount_ratio,
                             "max_volatility":vol_cap,"rsi_band":None,
                             "market":market_mode,"score":score_mode}
                        key=json.dumps(cfg,sort_keys=True)
                        if key not in local_seen:
                            local_seen.add(key)
                            local_configs.append(cfg)
    local_evaluated=[]
    for i,cfg in enumerate(local_configs,1):
        stats=simulate(dates,features,market,cfg)
        dd=abs(stats["maxDrawdownPct"] or 0)
        objective=(stats["totalReturnPct"] or -999)-0.35*dd+0.10*(stats["sharpe"] or 0)
        local_evaluated.append({"config":cfg,**stats,"objective":round(objective,4)})
        if i%150==0:
            print(f"V3.1 local-refined {i}/{len(local_configs)} ETF configurations",flush=True)
    evaluated.extend(local_evaluated)

    # V3.2: ten deterministic refinement rounds. Explore finer liquidity/amount/volatility
    # thresholds plus ETF trend filters and alternative momentum blends. MA10x2 remains
    # the only buy/sell trigger; trend fields only qualify or rank confirmed candidates.
    v32_configs=[]
    for liq in (10_000_000, 15_000_000, 20_000_000, 25_000_000, 30_000_000):
        for amount_ratio in (0.8, 0.9, 1.0, 1.1, 1.2):
            for vol_cap in (38, 39, 40, 41, 42):
                for market_mode in ("ma10x2", "ma10x2_ma20"):
                    for trend_filter in ("none", "above_ma20", "ma20_above_ma60", "above_ma20_and_ma60"):
                        for score_mode in ("fast", "balanced", "slow", "trend_fast", "trend_slow"):
                            v32_configs.append({
                                "min_amount20": liq, "min_amount_ratio": amount_ratio,
                                "max_volatility": vol_cap, "rsi_band": None,
                                "market": market_mode, "score": score_mode,
                                "trend_filter": trend_filter
                            })
    v32_evaluated=[]
    v32_round_summary=[]
    round_size=math.ceil(len(v32_configs)/10)
    for round_no in range(10):
        round_cfgs=v32_configs[round_no*round_size:(round_no+1)*round_size]
        round_results=[]
        for cfg in round_cfgs:
            stats=simulate(dates,features,market,cfg)
            dd=abs(stats["maxDrawdownPct"] or 0)
            objective=(stats["totalReturnPct"] or -999)-0.35*dd+0.10*(stats["sharpe"] or 0)
            row={"config":cfg,**stats,"objective":round(objective,4),"researchRound":round_no+1}
            v32_evaluated.append(row)
            round_results.append(row)
        if round_results:
            best_return=max(round_results,key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999))
            best_balanced=max(round_results,key=lambda x:x["objective"])
            v32_round_summary.append({
                "round":round_no+1,"configurations":len(round_cfgs),
                "bestReturnPct":best_return["totalReturnPct"],
                "bestReturnDrawdownPct":best_return["maxDrawdownPct"],
                "bestReturnSharpe":best_return["sharpe"],
                "bestBalancedReturnPct":best_balanced["totalReturnPct"],
                "bestBalancedDrawdownPct":best_balanced["maxDrawdownPct"],
                "bestBalancedObjective":best_balanced["objective"]
            })
        print(f"V3.2 refinement round {round_no+1}/10 complete ({len(round_cfgs)} configs)",flush=True)
    evaluated.extend(v32_evaluated)

    # V3.3: ten-round local refinement around the V3.2 leader.
    # Seven 5/10/20-session momentum blends are compared; MA10x2 remains
    # the only trade trigger and MA20/MA60 are qualification filters only.
    v33_configs=[]
    for liq in (15_000_000, 20_000_000, 25_000_000, 30_000_000):
        for amount_ratio in (0.9, 1.0, 1.1, 1.2):
            for vol_cap in (39, 40, 41, 42):
                for market_mode in ("ma10x2", "ma10x2_ma20"):
                    for trend_filter in ("none", "above_ma20", "above_ma20_and_ma60"):
                        for score_mode in ("w_10_30_60", "w_10_25_65", "w_15_25_60", "w_05_30_65", "w_15_30_55", "w_20_30_50", "w_05_25_70"):
                            v33_configs.append({
                                "min_amount20": liq, "min_amount_ratio": amount_ratio,
                                "max_volatility": vol_cap, "rsi_band": None,
                                "market": market_mode, "score": score_mode,
                                "trend_filter": trend_filter
                            })
    v33_evaluated=[]
    v33_round_summary=[]
    round_size=math.ceil(len(v33_configs)/10)
    for round_no in range(10):
        round_cfgs=v33_configs[round_no*round_size:(round_no+1)*round_size]
        round_results=[]
        for cfg in round_cfgs:
            stats=simulate(dates,features,market,cfg)
            dd=abs(stats["maxDrawdownPct"] or 0)
            objective=(stats["totalReturnPct"] or -999)-0.35*dd+0.10*(stats["sharpe"] or 0)
            row={"config":cfg,**stats,"objective":round(objective,4),"researchRound":round_no+1}
            v33_evaluated.append(row)
            round_results.append(row)
        if round_results:
            best_return=max(round_results,key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999))
            best_balanced=max(round_results,key=lambda x:x["objective"])
            v33_round_summary.append({
                "round":round_no+1,"configurations":len(round_cfgs),
                "bestReturnPct":best_return["totalReturnPct"],
                "bestReturnDrawdownPct":best_return["maxDrawdownPct"],
                "bestReturnSharpe":best_return["sharpe"],
                "bestBalancedReturnPct":best_balanced["totalReturnPct"],
                "bestBalancedDrawdownPct":best_balanced["maxDrawdownPct"],
                "bestBalancedObjective":best_balanced["objective"]
            })
        print(f"V3.3 refinement round {round_no+1}/10 complete ({len(round_cfgs)} configs)",flush=True)
    evaluated.extend(v33_evaluated)

    # V3.4: refine ETF-only participation/closing-strength filters around V3.3 leaders.
    # Volume ratio and CLV only qualify MA10-confirmed candidates; they never trigger trades.
    v34_configs = []
    v34_seen = set()
    for liq in (15_000_000, 20_000_000, 25_000_000, 30_000_000):
        for amount_ratio in (0.9, 1.0, 1.1, 1.2):
            for vol_cap in (39, 40, 41, 42, 43):
                for market_mode in ("ma10x2", "ma10x2_ma20"):
                    for trend_filter in ("none", "above_ma20", "above_ma20_and_ma60"):
                        for score_mode in ("w_10_30_60", "w_10_25_65", "w_15_25_60", "w_05_30_65", "w_15_30_55", "w_20_30_50", "w_05_25_70"):
                            for volume_ratio_min in (None, 0.9, 1.0, 1.1):
                                for clv_min in (None, 0.55, 0.65):
                                    cfg = {
                                        "min_amount20": liq, "min_amount_ratio": amount_ratio,
                                        "max_volatility": vol_cap, "rsi_band": None,
                                        "market": market_mode, "score": score_mode,
                                        "trend_filter": trend_filter,
                                        "volume_ratio_min": volume_ratio_min, "clv_min": clv_min
                                    }
                                    key = json.dumps(cfg, sort_keys=True)
                                    if key not in v34_seen:
                                        v34_seen.add(key)
                                        v34_configs.append(cfg)
    v34_evaluated = []
    v34_round_summary = []
    v34_round_size = math.ceil(len(v34_configs) / 10)
    for round_no in range(10):
        round_cfgs = v34_configs[round_no * v34_round_size:(round_no + 1) * v34_round_size]
        round_results = []
        for cfg in round_cfgs:
            stats = simulate(dates, features, market, cfg)
            dd = abs(stats["maxDrawdownPct"] or 0)
            objective = (stats["totalReturnPct"] or -999) - 0.35 * dd + 0.10 * (stats["sharpe"] or 0)
            row = {"config": cfg, **stats, "objective": round(objective, 4), "researchRound": round_no + 1}
            v34_evaluated.append(row)
            round_results.append(row)
        if round_results:
            best_return = max(round_results, key=lambda x: (x["totalReturnPct"], x["sharpe"] or -999))
            best_balanced = max(round_results, key=lambda x: x["objective"])
            v34_round_summary.append({
                "round": round_no + 1, "configurations": len(round_cfgs),
                "bestReturnPct": best_return["totalReturnPct"],
                "bestReturnDrawdownPct": best_return["maxDrawdownPct"],
                "bestReturnSharpe": best_return["sharpe"],
                "bestBalancedReturnPct": best_balanced["totalReturnPct"],
                "bestBalancedDrawdownPct": best_balanced["maxDrawdownPct"],
                "bestBalancedObjective": best_balanced["objective"]
            })
        print(f"V3.4 ETF refinement round {round_no + 1}/10 complete ({len(round_cfgs)} configs)", flush=True)
    evaluated.extend(v34_evaluated)

    by_objective = sorted(evaluated, key=lambda x: x["objective"], reverse=True)
    by_return = sorted(evaluated, key=lambda x: (x["totalReturnPct"], x["sharpe"] or -999), reverse=True)
    by_sharpe = sorted(evaluated, key=lambda x: (x["sharpe"] or -999, x["maxDrawdownPct"]), reverse=True)
    risk_controlled = sorted([x for x in evaluated if abs(x["maxDrawdownPct"] or 0) <= 25], key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999),reverse=True)
    # Parameter-level summaries expose whether a single threshold dominates by accident.
    parameter_summary = {}
    for key in ("min_amount20", "min_amount_ratio", "max_volatility", "market", "score", "rsi_band", "trend_filter"):
        values = []
        for value in sorted({str(x["config"].get(key, "none")) for x in evaluated}):
            group = [x for x in evaluated if str(x["config"].get(key, "none")) == value]
            values.append({
                "value": value, "configs": len(group),
                "meanReturnPct": round(mean([x["totalReturnPct"] for x in group]), 2),
                "meanDrawdownPct": round(mean([x["maxDrawdownPct"] for x in group]), 2),
                "meanSharpe": round(mean([x["sharpe"] or 0 for x in group]), 3)
            })
        parameter_summary[key] = values
    # Independent ETF stop-loss research: compare a broad sweep, then refine the strongest
    # thresholds around three distinct ETF-specific entry-filter leaders.
    stop_levels = [None] + [x / 100 for x in range(3, 13)]
    seed_configs = []
    for row in (by_objective[:3] + by_return[:3] + by_sharpe[:3]):
        if row["config"] not in seed_configs:
            seed_configs.append(row["config"])
    stop_rounds = []
    seen_stop = set()
    def eval_stop_round(round_name, levels):
        rows = []
        for cfg_index, cfg in enumerate(seed_configs):
            for level in levels:
                key = (json.dumps(cfg, sort_keys=True), level)
                if key in seen_stop:
                    continue
                seen_stop.add(key)
                stats = simulate(dates, features, market, cfg, stop_pct=level)
                rows.append({"config": cfg, "stopLossPct": None if level is None else round(level * 100, 2), **stats,
                             "researchRound": round_name})
        stop_rounds.append({"round": round_name, "tested": len(rows), "results": rows})
        print(f"ETF stop-loss {round_name}: {len(rows)} matched variants complete", flush=True)
        return rows
    stop_all = []
    stop_all.extend(eval_stop_round("R1 broad 3%-12% sweep", stop_levels))
    r1_sorted = sorted([x for x in stop_all if x["stopLossPct"] is not None],
                       key=lambda x: (x["sharpe"] or -999, x["maxDrawdownPct"]), reverse=True)
    r1_best = [x["stopLossPct"] for x in r1_sorted[:3]]
    r2_levels = sorted({max(2.0, min(13.0, base + delta)) / 100 for base in r1_best for delta in (-1.0, -0.5, 0.5, 1.0)})
    stop_all.extend(eval_stop_round("R2 half-point local refinement", r2_levels))
    r2_rows = stop_all[len(stop_rounds[0]["results"]):]
    r2_sorted = sorted([x for x in r2_rows if x["stopLossPct"] is not None],
                       key=lambda x: (x["sharpe"] or -999, x["maxDrawdownPct"]), reverse=True)
    r2_best = [x["stopLossPct"] for x in r2_sorted[:3]]
    r3_levels = sorted({max(2.0, min(14.0, base + delta)) / 100 for base in r2_best for delta in (-0.5, -0.25, 0.25, 0.5)})
    stop_all.extend(eval_stop_round("R3 quarter-point precision refinement", r3_levels))
    stop_ranked = sorted(stop_all, key=lambda x: (x["sharpe"] or -999, x["maxDrawdownPct"]), reverse=True)
    report = {
        "version": "etf-ma10.8.0-stoploss",
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "dataAsOf": source.get("asOf"),
        "universe": {"requested": 44, "usable": len(items), "tickers": audit},
        "history": {"tradingDays": len(dates), "firstDate": dates[0], "lastDate": dates[-1],
                    "marketVaneBars": len(vane), "marketVaneFirst": vane[0].get("date"), "marketVaneLast": vane[-1].get("date")},
        "method": {
            "tradeTrigger": "ETF close above MA10 for two consecutive sessions: buy next session open; close below MA10 for two consecutive sessions: sell next session open. No other indicator independently triggers entry or exit.",
            "portfolio": "Top4 ETF portfolio, up to four equal-budget positions; no forced time exit or auxiliary-indicator exit; residual positions liquidated at final close for accounting.",
            "auxiliaryFilters": "ETF-specific prior-20-session average traded amount, current amount ratio, 20-session annualized volatility, RSI and optional 588110 market regime only qualify/rank MA10-confirmed entries.",
            "costs": {"buy": BUY_COST, "sell": SELL_COST, "commissionEachSide": 0.00025, "slippageEachSide": 0.001, "stampDuty": 0},
            "limitations": [
                "Current 44-ETF universe is applied retrospectively; survivorship/universe-selection bias remains.",
                "recommendations.json does not contain reliable ETF turnover rate, NAV premium/discount or index tracking-error history; these fields are not fabricated or used.",
                "No minimum RMB 5 commission is modeled; no market impact or limit-up/down queue simulation.",
                "The 588110 market regime is an optional broad technology-market filter, not a universal ETF benchmark."
            ]
        },
        "baselinePureMA10Top4": baseline_result,
        "stopLossResearch": {"method": "Same ETF-specific MA10x2 entry filters, matched config and transaction costs; close-based stop confirmation and next-session-open execution.", "rounds": [{"round": x["round"], "tested": x["tested"]} for x in stop_rounds], "variantsTested": len(stop_all), "top30BySharpe": stop_ranked[:30], "allResults": stop_all},
        "configurationsTested": len(configs) + len(fine_configs) + len(precision_configs) + len(local_configs) + len(v32_configs) + len(v33_configs) + len(v34_configs),
        "precisionConfigurationsTested": len(precision_configs),
        "localRefinementConfigurationsTested": len(local_configs),
        "localRefinementTop20ByObjective": sorted(local_evaluated,key=lambda x:x["objective"],reverse=True)[:20],
        "localRefinementTop20ByReturn": sorted(local_evaluated,key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999),reverse=True)[:20],
        "precisionTop20ByObjective": sorted(precision_evaluated,key=lambda x:x["objective"],reverse=True)[:20],
        "precisionTop20ByReturn": sorted(precision_evaluated,key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999),reverse=True)[:20],
        "riskControlledMaxDrawdown25Pct": risk_controlled[:20],
        "broadConfigurationsTested": len(configs),
        "fineConfigurationsTested": len(fine_configs),
        "localRefinementConfigurationsTested": len(local_configs),
        "v32TenRoundConfigurationsTested": len(v32_configs),
        "v33TenRoundConfigurationsTested": len(v33_configs),
        "v34TenRoundConfigurationsTested": len(v34_configs),
        "v34TenRoundSummary": v34_round_summary,
        "v34TenRoundTop20ByReturn": sorted(v34_evaluated, key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999), reverse=True)[:20],
        "v34TenRoundTop20ByObjective": sorted(v34_evaluated, key=lambda x:x["objective"], reverse=True)[:20],
        "v34TenRoundRiskControlled25Pct": sorted([x for x in v34_evaluated if abs(x["maxDrawdownPct"] or 0) <= 25], key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999), reverse=True)[:20],
        "v33TenRoundSummary": v33_round_summary,
        "v33TenRoundTop20ByReturn": sorted(v33_evaluated, key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999), reverse=True)[:20],
        "v33TenRoundTop20ByObjective": sorted(v33_evaluated, key=lambda x:x["objective"], reverse=True)[:20],
        "v33TenRoundRiskControlled25Pct": sorted([x for x in v33_evaluated if abs(x["maxDrawdownPct"] or 0) <= 25], key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999), reverse=True)[:20],
        "v32TenRoundSummary": v32_round_summary,
        "v32TenRoundTop20ByReturn": sorted(v32_evaluated, key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999), reverse=True)[:20],
        "v32TenRoundTop20ByObjective": sorted(v32_evaluated, key=lambda x:x["objective"], reverse=True)[:20],
        "v32TenRoundRiskControlled25Pct": sorted([x for x in v32_evaluated if abs(x["maxDrawdownPct"] or 0) <= 25], key=lambda x:(x["totalReturnPct"],x["sharpe"] or -999), reverse=True)[:20],
        "rankingObjective": "full-period return - 0.35 * absolute max drawdown + 0.10 * Sharpe; research ranking only, not a validation claim",
        "bestBalancedObjective": by_objective[0] if by_objective else None,
        "top20ByObjective": by_objective[:20],
        "top20ByReturn": by_return[:20],
        "top20BySharpe": by_sharpe[:20],
        "fineTop20ByObjective": sorted(fine_evaluated, key=lambda x: x["objective"], reverse=True)[:20],
        "riskControlledMaxDrawdown25Pct": risk_controlled[:20],
        "parameterSummary": parameter_summary,
        "status": "RESEARCH_ONLY"
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "version": report["version"], "dataAsOf": report["dataAsOf"],
        "usableEtfs": len(items), "configurationsTested": len(configs) + len(fine_configs) + len(precision_configs) + len(local_configs) + len(v32_configs),
        "precisionConfigurationsTested": len(precision_configs),
        "localRefinementConfigurationsTested": len(local_configs),
        "baseline": baseline_result, "bestBalancedObjective": report["bestBalancedObjective"]
    }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
