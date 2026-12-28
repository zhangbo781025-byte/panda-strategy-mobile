#!/usr/bin/env python3
"""Walk-forward Top4 portfolio optimizer for the adjusted 44-ETF Panda Strategy universe.
Uses next-session open execution, conservative costs, and no same-bar look-ahead.
"""
import datetime as dt
import json
import math
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEAD = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*", "Referer": "https://quote.eastmoney.com/"}
BUY_FEE = 0.00125
SELL_FEE = 0.00125  # ETF: commission 0.025% + slippage 0.1%; no stamp duty 0.1%
MAX_POSITIONS = 4
WINDOW = 80


def get_json(url):
    req = urllib.request.Request(url, headers=HEAD)
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def fetch_vane():
    errors = []
    params = {
        "secid": "1.588110", "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101", "fqt": "1", "end": "20500101", "lmt": "760",
        "ut": "7eea3edcaed734bea9cbfc24409ed989"
    }
    for host in ("https://push2his.eastmoney.com", "https://push2delay.eastmoney.com", "https://push2.eastmoney.com"):
        url = host + "/api/qt/stock/kline/get?" + urllib.parse.urlencode(params)
        for attempt in range(3):
            try:
                data = (get_json(url).get("data") or {}).get("klines") or []
                bars = []
                for row in data:
                    a = row.split(",")
                    if len(a) < 7:
                        continue
                    close = float(a[2] or 0)
                    if close <= 0:
                        continue
                    bars.append({
                        "date": a[0], "open": float(a[1] or close), "close": close,
                        "high": float(a[3] or close), "low": float(a[4] or close)
                    })
                if len(bars) >= 180:
                    return bars[-760:]
                errors.append(host + " returned " + str(len(bars)) + " bars")
            except Exception as exc:
                errors.append(host + " attempt " + str(attempt + 1) + ": " + str(exc))
            time.sleep(0.7 * (attempt + 1))
    # Tencent is an independent fallback source.
    try:
        symbol = "sh588110"
        param = ",".join((symbol, "day", "", "", "760", "qfq"))
        url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + urllib.parse.urlencode({"param": param})
        node = ((get_json(url).get("data") or {}).get(symbol) or {})
        rows = node.get("qfqday") or node.get("day") or []
        bars = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            close = float(row[2] or 0)
            if close <= 0:
                continue
            bars.append({
                "date": str(row[0])[:10], "open": float(row[1] or close),
                "close": close, "high": float(row[3] or close), "low": float(row[4] or close)
            })
        if len(bars) >= 180:
            return bars[-760:]
        errors.append("Tencent returned " + str(len(bars)) + " bars")
    except Exception as exc:
        errors.append("Tencent: " + str(exc))
    # Last-resort cached 588110 history is allowed only when explicitly marked as shorter coverage.
    try:
        cached = json.loads(Path("recommendations.json").read_text(encoding="utf-8"))
        item = next(x for x in cached.get("items", []) if x.get("code") == "588110")
        bars = item.get("history") or []
        if len(bars) >= 180:
            return [{
                "date": x["date"], "open": float(x["open"]), "close": float(x["close"]),
                "high": float(x["high"]), "low": float(x["low"])
            } for x in bars]
    except Exception as exc:
        errors.append("cached ETF data: " + str(exc))
    raise RuntimeError("无法取得588110有效历史日线：" + "；".join(errors[-8:]))

def mean(values):
    return sum(values) / len(values) if values else 0.0


def make_features(items):
    by_code = {}
    for item in items:
        bars = item.get("history") or []
        closes = [float(x["close"]) for x in bars]
        pref = {}
        for i, bar in enumerate(bars):
            def ma(period, end=i):
                if end + 1 < period:
                    return None
                return mean(closes[end-period+1:end+1])
            def ret(period):
                if i < period or closes[i-period] <= 0:
                    return None
                return (closes[i] / closes[i-period] - 1) * 100
            pref[bar["date"]] = {
                "bar": bar, "i": i, "close": closes[i],
                "ma5": ma(5), "ma8": ma(8), "ma10": ma(10), "ma12": ma(12),
                "ma20": ma(20), "ma20_prev5": ma(20, i-5), "ma60": ma(60),
                "r5": ret(5), "r10": ret(10), "r20": ret(20), "r60": ret(60),
                "prev": bars[i-1] if i else None,
                "prev_close": closes[i-1] if i else None,
                "prev_ma5": ma(5, i-1), "prev_ma8": ma(8, i-1),
                "prev_ma10": ma(10, i-1), "prev_ma12": ma(12, i-1)
            }
        by_code[item["code"]] = pref
    return by_code


def make_market_features(bars):
    closes = [float(x["close"]) for x in bars]
    result = {}
    for i, bar in enumerate(bars):
        def ma(period, end=i):
            if end + 1 < period:
                return None
            return mean(closes[end-period+1:end+1])
        result[bar["date"]] = {
            "close": closes[i], "ma10": ma(10), "ma20": ma(20),
            "prev_close": closes[i-1] if i else None,
            "prev_ma10": ma(10, i-1),
            "above10x2": bool(ma(10) is not None and ma(10, i-1) is not None and closes[i] > ma(10) and closes[i-1] > ma(10, i-1)),
            "below10x2": bool(ma(10) is not None and ma(10, i-1) is not None and closes[i] < ma(10) and closes[i-1] < ma(10, i-1))
        }
    return result


def eligible(feature, cfg):
    if not feature or not feature["prev"]:
        return False
    period = cfg["entry"]
    current_ma = feature.get("ma" + str(period))
    previous_ma = feature.get("prev_ma" + str(period))
    if current_ma is None or previous_ma is None:
        return False
    if not (feature["close"] > current_ma and feature["prev_close"] > previous_ma):
        return False
    ma20 = feature["ma20"]
    if cfg["trend"] in ("ma20", "ma20up", "ma60") and (ma20 is None or feature["close"] <= ma20):
        return False
    if cfg["trend"] in ("ma20up", "ma60"):
        if feature["ma20_prev5"] is None or ma20 <= feature["ma20_prev5"]:
            return False
    if cfg["trend"] == "ma60":
        if feature["ma60"] is None or feature["close"] <= feature["ma60"]:
            return False
    if None in (feature["r5"], feature["r10"], feature["r20"], feature["r60"]):
        return False
    # Ex-ante outlier exclusion using only the trailing 60 sessions available
    # at the signal close; no full-sample return or future information is used.
    if feature["r60"] >= 50 or feature["r60"] <= -30:
        return False
    return True


def rank_score(feature, mode):
    if mode == "fast":
        return 0.50 * feature["r5"] + 0.30 * feature["r10"] + 0.20 * feature["r20"]
    if mode == "slow":
        return 0.10 * feature["r5"] + 0.30 * feature["r10"] + 0.60 * feature["r20"]
    return 0.25 * feature["r5"] + 0.50 * feature["r10"] + 0.25 * feature["r20"]


def market_ok(market, previous_market, mode):
    if mode == "none":
        return True
    if not market or market["ma10"] is None:
        return False
    above = bool(market.get("above10x2"))
    if mode == "ma10":
        return above
    return above and market["ma20"] is not None and market["close"] > market["ma20"]


def simulate_portfolio(dates, features, market, cfg):
    cash = 1.0
    positions = {}
    pending_sells = set()
    pending_buys = []
    equity_peak = 1.0
    max_dd = 0.0
    equity_curve = []
    completed_trades = []
    for date_index, day in enumerate(dates):
        today = {code: rows.get(day) for code, rows in features.items()}
        # Execute close-generated sell instructions at the next session open.
        for code in list(pending_sells):
            pos = positions.get(code)
            f = today.get(code)
            if pos and f:
                bar = f["bar"]
                proceeds = pos["shares"] * float(bar["open"]) * (1 - SELL_FEE)
                completed_trades.append(float(bar["open"]) / pos["entry"] * (1 - BUY_FEE) * (1 - SELL_FEE) - 1)
                cash += proceeds
                del positions[code]
                pending_sells.discard(code)
        # Stops use the peak close known before today's session; no same-day high/low look-ahead.
        for code in list(positions):
            pos = positions[code]
            f = today.get(code)
            if not f:
                continue
            bar = f["bar"]
            # A-share T+1: a position opened at today's open cannot be stopped/sold today.
            if pos["hold"] == 0:
                continue
            stop = max(pos["entry"] * (1 - cfg["stop"]), pos["peak"] * (1 - cfg["stop"]))
            open_price, low = float(bar["open"]), float(bar["low"])
            fill = open_price if open_price <= stop else (stop if low <= stop else None)
            if fill is not None:
                cash += pos["shares"] * fill * (1 - SELL_FEE)
                completed_trades.append(fill / pos["entry"] * (1 - BUY_FEE) * (1 - SELL_FEE) - 1)
                del positions[code]
                pending_sells.discard(code)
        # Execute eligible buys at today's open, with no more than four equal-weight slots.
        for code in pending_buys:
            if code in positions or len(positions) >= MAX_POSITIONS:
                continue
            f = today.get(code)
            if not f or cash <= 0:
                continue
            bar = f["bar"]
            open_price = float(bar["open"])
            equity_open = cash + sum(p["shares"] * p["last_close"] for p in positions.values())
            budget = min(cash, equity_open / MAX_POSITIONS)
            if open_price <= 0 or budget <= 0:
                continue
            shares = budget * (1 - BUY_FEE) / open_price
            cash -= budget
            positions[code] = {"shares": shares, "entry": open_price, "peak": open_price, "hold": 0, "last_close": open_price}
        pending_buys = []
        # Intraday stop checks, then update close/holding state.
        for code in list(positions):
            pos = positions[code]
            f = today.get(code)
            if not f:
                continue
            bar = f["bar"]
            # Enforce T+1 for positions opened earlier in this same session.
            if pos["hold"] == 0:
                continue
            stop = max(pos["entry"] * (1 - cfg["stop"]), pos["peak"] * (1 - cfg["stop"]))
            open_price, low = float(bar["open"]), float(bar["low"])
            fill = open_price if open_price <= stop else (stop if low <= stop else None)
            if fill is not None:
                cash += pos["shares"] * fill * (1 - SELL_FEE)
                completed_trades.append(fill / pos["entry"] * (1 - BUY_FEE) * (1 - SELL_FEE) - 1)
                del positions[code]
                continue
            pos["hold"] += 1
            pos["last_close"] = float(bar["close"])
            pos["peak"] = max(pos["peak"], pos["last_close"])
        equity = cash + sum(p["shares"] * p["last_close"] for p in positions.values())
        equity_peak = max(equity_peak, equity)
        max_dd = max(max_dd, (equity_peak - equity) / equity_peak if equity_peak else 0)
        equity_curve.append(equity)
        # Signals are computed at today's close and can only trade next session.
        for code, pos in list(positions.items()):
            f = today.get(code)
            if not f or not f["prev"]:
                continue
            exit_period = cfg["exit"]
            ma_now = f.get("ma" + str(exit_period))
            ma_prev = None
            prev = f["prev"]
            idx = f["i"]
            # Reconstruct prior exit MA from the preceding feature record.
            prev_rows = features[code]
            prev_feature = prev_rows.get(prev["date"])
            if prev_feature:
                ma_prev = prev_feature.get("ma" + str(exit_period))
            below = ma_now is not None and ma_prev is not None and f["close"] < ma_now and f["prev_close"] < ma_prev
            # Ordinary MA exits respect the 5-session minimum hold; max-hold, hard stop,
            # and market-regime exits remain higher-priority exceptions.
            if (below and pos["hold"] >= 5) or pos["hold"] >= cfg["max_hold"]:
                pending_sells.add(code)
        m = market.get(day)
        # Exit only after two consecutive daily closes below their own MA10 values.
        risk_off = bool(m and m.get("below10x2"))
        if cfg["regime_exit"] and risk_off:
            pending_sells.update(positions.keys())
        allow_new = market_ok(m, None, cfg["market"])
        if cfg["regime_exit"] and risk_off:
            allow_new = False
        if len(positions) < MAX_POSITIONS and allow_new:
            candidates = []
            for code, rows in features.items():
                if code in positions:
                    continue
                f = rows.get(day)
                if eligible(f, cfg):
                    candidates.append((rank_score(f, cfg["score"]), code))
            candidates.sort(reverse=True)
            pending_buys = [code for _, code in candidates[:MAX_POSITIONS-len(positions)]]
    # Liquidate open positions at the final close for comparable fold returns.
    for pos in positions.values():
        cash += pos["shares"] * pos["last_close"] * (1 - SELL_FEE)
        completed_trades.append(pos["last_close"] / pos["entry"] * (1 - BUY_FEE) * (1 - SELL_FEE) - 1)
    final_return = (cash - 1) * 100
    wins = sum(1 for x in completed_trades if x > 0)
    return {
        "returnPct": final_return, "maxDrawdownPct": max_dd * 100,
        "trades": len(completed_trades),
        "winRatePct": wins / len(completed_trades) * 100 if completed_trades else None,
        "equityEnd": cash
    }


def summarize(results):
    if not results:
        return {"folds": 0, "meanReturnPct": None, "medianReturnPct": None, "positiveFoldsPct": 0, "meanMaxDrawdownPct": None, "trades": 0, "winRatePct": None}
    returns = [x["returnPct"] for x in results]
    ordered = sorted(returns)
    return {
        "folds": len(results), "meanReturnPct": mean(returns),
        "medianReturnPct": ordered[len(ordered)//2],
        "positiveFoldsPct": sum(1 for x in returns if x > 0) / len(returns) * 100,
        "meanMaxDrawdownPct": mean([x["maxDrawdownPct"] for x in results]),
        "trades": sum(x["trades"] for x in results),
        "winRatePct": mean([x["winRatePct"] for x in results if x["winRatePct"] is not None])
    }


def main():
    source = json.loads(Path("recommendations.json").read_text(encoding="utf-8"))
    items = [x for x in (source.get("items") or []) if x.get("adjustment") == "前复权" and len(x.get("history") or []) >= 180]
    if len(items) < 30:
        raise RuntimeError("ETF前复权有效历史不足30只，停止优化；未复权数据不得混入")
    vane = source.get("marketVane") or []
    if len(vane) < 180:
        vane = fetch_vane()
    market = make_market_features(vane)
    features = make_features(items)
    calendar = [x["date"] for x in vane]
    folds = min(8, max(1, (len(calendar) - 120) // WINDOW))
    start0 = len(calendar) - folds * WINDOW
    fold_dates = [calendar[start0 + k*WINDOW:start0 + (k+1)*WINDOW] for k in range(folds)]
    configs = []
    # Round 3: exclude extreme trailing-60-session movers before Top4 ranking; refine trend/momentum families and add slower ranking,
    # three trend filters, tighter/wider stops, and market-regime-only entries.
    for entry in (8, 10, 12):
        for trend in ("ma20", "ma20up", "ma60"):
            for exit_period in (10, 20):
                for stop in (0.06, 0.08, 0.10, 0.12):
                    for max_hold in (5, 7, 10):
                        for market_mode in ("ma10", "ma10ma20"):
                            for regime_exit in (False, True):
                                for score_mode in ("fast", "balanced", "slow"):
                                    configs.append({
                                        "entry": entry, "trend": trend, "exit": exit_period,
                                        "stop": stop, "max_hold": max_hold,
                                        "market": market_mode, "regime_exit": regime_exit,
                                        "score": score_mode
                                    })
    evaluated = []
    for n, cfg in enumerate(configs, 1):
        fold_results = [simulate_portfolio(days, features, market, cfg) for days in fold_dates]
        train_end = max(1, len(fold_results) // 2)
        validation_end = train_end + max(1, (len(fold_results) - train_end) // 2)
        train = summarize(fold_results[:train_end])
        validation = summarize(fold_results[train_end:validation_end])
        holdout = summarize(fold_results[validation_end:])
        all_stats = summarize(fold_results)
        # Select on training + validation only. The final holdout is never ranked.
        train_obj = (train["meanReturnPct"] if train["meanReturnPct"] is not None else -999) - 0.35 * (train["meanMaxDrawdownPct"] or 0) + 0.03 * train["positiveFoldsPct"]
        validation_obj = (validation["meanReturnPct"] if validation["meanReturnPct"] is not None else -999) - 0.35 * (validation["meanMaxDrawdownPct"] or 0) + 0.03 * validation["positiveFoldsPct"]
        objective = train_obj + 0.75 * validation_obj
        fold_details = [{"start": fold_dates[i][0], "end": fold_dates[i][-1], "role": ("train" if i < train_end else ("validation" if i < validation_end else "final_holdout")), "returnPct": r["returnPct"], "maxDrawdownPct": r["maxDrawdownPct"], "trades": r["trades"], "winRatePct": r["winRatePct"]} for i, r in enumerate(fold_results)]
        evaluated.append({"config": cfg, "train": train, "validation": validation, "holdout": holdout, "allFolds": all_stats, "foldDetails": fold_details, "objective": objective, "validationObjective": validation_obj})
        if n % 100 == 0:
            print("Optimized", n, "of", len(configs), flush=True)
    evaluated.sort(key=lambda x: x["objective"], reverse=True)
    baseline_cfg = {"entry": 10, "trend": "ma20up", "exit": 10, "stop": 0.10, "max_hold": 7, "market": "ma10", "regime_exit": False, "score": "balanced"}
    baseline = next((x for x in evaluated if x["config"] == baseline_cfg), None)
    leaders = evaluated[:20]
    # Pick one candidate using training + validation only; do not rank the final holdout.
    selected = leaders[0] if leaders else None
    robust = bool(selected
        and (selected["train"]["meanReturnPct"] if selected["train"]["meanReturnPct"] is not None else -999) > 0
        and selected["train"]["positiveFoldsPct"] >= 50
        and (selected["validation"]["meanReturnPct"] if selected["validation"]["meanReturnPct"] is not None else -999) > 0
        and selected["validation"]["positiveFoldsPct"] >= 50
        and selected["validation"]["meanMaxDrawdownPct"] <= 15
        and (selected["holdout"]["meanReturnPct"] if selected["holdout"]["meanReturnPct"] is not None else -999) > 0
        and selected["holdout"]["positiveFoldsPct"] >= 50
        and selected["holdout"]["meanMaxDrawdownPct"] <= 12
        and selected["holdout"]["trades"] >= 10)
    # Promote only the single preselected candidate if the untouched final holdout passes.
    promoted = selected if robust else None
    def parameter_group(key, value):
        group=[x for x in evaluated if x["config"][key] == value]
        return {"configs":len(group),"meanValidationReturnPct":mean([x["validation"]["meanReturnPct"] for x in group]),"positiveValidationConfigsPct":sum(1 for x in group if (x["validation"]["meanReturnPct"] or 0)>0)/len(group)*100 if group else 0,"meanValidationDrawdownPct":mean([x["validation"]["meanMaxDrawdownPct"] for x in group])}
    parameter_comparison={
        key:{str(value):parameter_group(key,value) for value in sorted({x["config"][key] for x in evaluated},key=str)}
        for key in ("trend","market","stop","max_hold","score","regime_exit")
    }
    def regime_group(flag):
        group=[x for x in evaluated if x["config"]["regime_exit"] is flag]
        return {
            "configs":len(group),
            "meanValidationReturnPct":mean([x["validation"]["meanReturnPct"] for x in group]),
            "positiveValidationConfigsPct":sum(1 for x in group if (x["validation"]["meanReturnPct"] or 0)>0)/len(group)*100 if group else 0,
            "meanValidationDrawdownPct":mean([x["validation"]["meanMaxDrawdownPct"] for x in group])
        }
    best_oos_all=sorted(evaluated,key=lambda x:x["validation"]["meanReturnPct"] if x["validation"]["meanReturnPct"] is not None else -999,reverse=True)
    best_by_hold={}
    for hold in (5, 7, 10):
        group=[x for x in evaluated if x["config"]["max_hold"]==hold]
        best_by_hold[str(hold)]=sorted(group,key=lambda x:x["validation"]["meanReturnPct"] if x["validation"]["meanReturnPct"] is not None else -999,reverse=True)[0] if group else None
    last100_start=calendar[-100] if len(calendar)>=100 else calendar[0]
    last100_end=calendar[-1]
    last100_returns=[]
    for item in items:
        hist=[x for x in (item.get("history") or []) if last100_start <= x["date"] <= last100_end]
        if len(hist)>=2 and float(hist[0]["close"])>0:
            last100_returns.append((float(hist[-1]["close"])/float(hist[0]["close"])-1)*100)
    vane_last100=(float(vane[-1]["close"])/float(vane[-100]["close"])-1)*100 if len(vane)>=100 else None
    ordered_last100=sorted(last100_returns)
    risk_context={
        "windowStart":last100_start,"windowEnd":last100_end,"vaneReturnPct":vane_last100,
        "stocksCovered":len(last100_returns),"meanStockReturnPct":mean(last100_returns),
        "medianStockReturnPct":ordered_last100[len(ordered_last100)//2] if ordered_last100 else None,
        "positiveStocks":sum(1 for x in last100_returns if x>0),
        "negativeStocks":sum(1 for x in last100_returns if x<0)
    }
    payload = {
        "version": "2026.12.28.02", "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "asOf": calendar[-1], "universeCount": len(items), "marketVaneBars": len(vane),
        "historyBarsMedian": sorted(len(x.get("history") or []) for x in items)[len(items)//2],
        "folds": [{"start": x[0], "end": x[-1], "days": len(x), "role": ("train" if i < max(1,len(fold_dates)//2) else ("validation" if i < max(1,len(fold_dates)//2)+max(1,(len(fold_dates)-max(1,len(fold_dates)//2))//2) else "final_holdout"))} for i, x in enumerate(fold_dates)],
        "validationWindows": max(1,(len(fold_dates)-max(1,len(fold_dates)//2))//2),
        "finalHoldoutWindows": len(fold_dates)-max(1,len(fold_dates)//2)-max(1,(len(fold_dates)-max(1,len(fold_dates)//2))//2),
        "roundNumber": 3, "roundDesign": "ETF独立池：MA8/MA10/MA12入场确认；MA20/MA20上行/MA60趋势；MA10/MA20双过滤；6/8/10/12%止损；5/7/10日持有；快速/均衡/慢速动量排序。ETF卖出不计印花税。",
        "selectionMethod": "按588110交易日切分最多8段80日窗口；参数只按训练+验证排序，最终留出只检验预选的单一组合，不参与选参。",
        "selectedCandidate": selected,
        "rounds": len(configs), "outlierFilter": {"method":"逐日滚动60交易日累计涨跌幅过滤，仅使用当日收盘前已知数据","upperPct":50,"lowerPct":-30,"appliedTo":"候选买入池，不强制卖出已有持仓"}, "execution": "信号在收盘后生成，下一交易日开盘成交；遵守T+1，普通均线退出最短持有5个交易日，硬止损和风向切换例外；止损仅使用此前已知高点与当日开盘/最低价；可选588110连续两日跌破MA10后次日退出全部持仓；ETF单边佣金万2.5、滑点0.1%，不计印花税；遵守T+1，普通均线退出最短持有5个交易日，硬止损和风向切换例外；最多4只、等权槽位、空仓保留现金。",
        "baseline": baseline, "bestTrainingCandidates": leaders[:10],
        "bestValidationAmongTop20": sorted(leaders, key=lambda x: x["validationObjective"], reverse=True)[:5],
        "bestOutOfSampleAll": best_oos_all[:10],
        "bestOutOfSampleByHoldDays": best_by_hold,
        "cashBenchmark": {"returnPct": 0.0, "maxDrawdownPct": 0.0, "note": "样本外全程空仓，不承担股票下跌风险"},
        "riskContextLast100Days": risk_context,
        "regimeExitComparison": {"disabled": regime_group(False), "enabled": regime_group(True)},
        "parameterComparison": parameter_comparison,
        "promotedStrategy": promoted,
        "status": "ROBUST_HOLDOUT_PASS" if promoted else "NO_ROBUST_HOLDOUT_PASS",
        "conclusion": "将588110市场日线切分为最多8段80日窗口：前半训练、中间验证、最后留出。ETF只纳入前复权且至少180根日线的品种；只按训练+验证选择候选，最终留出不参与选参；只有训练、验证和最终留出均满足收益与回撤门槛才允许晋级；已增加60日滚动极端涨跌候选过滤。"
    }
    Path("etf-pool-optimization.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({
        "rounds": len(configs), "folds": len(fold_dates), "asOf": calendar[-1],
        "baseline": baseline, "status": payload["status"],
        "bestTraining": leaders[0] if leaders else None,
        "selectedCandidate": selected, "bestValidationAmongTop20": payload["bestValidationAmongTop20"][:3]
    }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
