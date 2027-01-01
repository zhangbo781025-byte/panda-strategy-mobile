#!/usr/bin/env python3
"""Research independent strategy families with point-in-time signals and next-open fills.

Research runner: triggered on main-branch updates to this script and its input data.
"""
import datetime as dt
import json
import math
import re
import statistics
import urllib.parse
import urllib.request
from pathlib import Path

BUY_FEE = 0.00125
SELL_FEE_STOCK = 0.00175
SELL_FEE_ETF = 0.00125
MAX_POSITIONS = 4
WINDOWS = 10
WINDOW_DAYS = 70
FAMILIES = ("trend", "breakout", "volume_breakout", "reversal", "residual", "dual_momentum", "pullback_trend", "volatility_adjusted", "low_vol_trend", "weekly_reversal", "residual_reversal", "momentum_skip5", "turnover_ordering", "ma_crossover", "donchian55", "high52_momentum", "volatility_breakout", "rsi2_mean_reversion", "relative_strength_trend", "qc_momentum_12m_skip21", "qc_short_term_reversal_21d", "qc_low_vol_252d", "qc_momentum_volume")
HOLD_PERIODS = (5, 7, 10, 15)
# Regime filters must use the broad-market index, never the corrupted 588110 series.
MARKET_MODES = ("none", "broad_ma20ma60")


def avg(xs):
    return sum(xs) / len(xs) if xs else None


def normalize_market_date(value):
    raw = str(value or "").strip()
    match = re.match(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})", raw)
    if match:
        return "-".join(match.groups())
    return raw[:10].replace("/", "-")


def fetch_broad_market_index(expected_dates=None):
    """Fetch CSI All Share (000985), falling back to Shanghai Composite (000001)."""
    errors = []
    expected = {normalize_market_date(x) for x in (expected_dates or [])}
    def overlap_pct(bars):
        dates = {normalize_market_date(x.get("date")) for x in bars}
        if not expected:
            return 100.0
        if not dates:
            return 0.0
        # Compare only expected sessions within this index's actual coverage.
        # CSI All Share starts later than the Shanghai Composite; pre-launch dates
        # must not be counted as missing observations.
        first,last=min(dates),max(dates)
        relevant={d for d in expected if first<=d<=last}
        return len(relevant & dates)/len(relevant)*100 if relevant else 0.0
    # Prefer BaoStock's dedicated daily index endpoint. Previous Sina fallback
    # could return distorted/incorrect index bars; keep strict OHLC/jump/coverage
    # gates and never silently accept a partial calendar.
    try:
        import baostock as bs
        login = bs.login()
        if login.error_code != "0":
            raise RuntimeError("BaoStock login failed: " + login.error_msg)
        try:
            for code in ("000985", "000001"):
                symbol = "sh." + code
                rs = bs.query_history_k_data_plus(
                    symbol, "date,code,open,high,low,close,volume,amount,pctChg",
                    start_date=min(expected) if expected else "2018-01-01",
                    end_date=dt.date.today().isoformat(),
                    frequency="d", adjustflag="3"
                )
                if rs.error_code != "0":
                    errors.append(code + " BaoStock " + rs.error_msg)
                    continue
                bars = []
                while rs.next():
                    row = dict(zip(rs.fields, rs.get_row_data()))
                    try:
                        bar = {
                            "date": normalize_market_date(row.get("date")),
                            "open": float(row.get("open") or 0),
                            "high": float(row.get("high") or 0),
                            "low": float(row.get("low") or 0),
                            "close": float(row.get("close") or 0)
                        }
                    except (TypeError, ValueError):
                        continue
                    if bar["open"] > 0 and bar["close"] > 0 and bar["high"] > 0 and bar["low"] > 0:
                        bars.append(bar)
                bars.sort(key=lambda x: x["date"])
                valid, quality = validate_index_series(bars)
                overlap = overlap_pct(bars)
                if valid and overlap >= 95:
                    return code, bars[-10000:], "BaoStock指数日线"
                errors.append(code + " BaoStock overlap=" + str(round(overlap,1)) +
                              "% quality=" + json.dumps(quality, ensure_ascii=False))
        finally:
            bs.logout()
    except Exception as exc:
        errors.append("BaoStock index source " + str(exc))
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
        "Accept": "application/json,text/plain,*/*",
        "Referer": "https://quote.eastmoney.com/"
    }
    for code in ("000985", "000001"):
        params = {
            "secid": "1." + code, "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "klt": "101", "fqt": "0", "end": "20500101", "lmt": "10000",
            "ut": "7eea3edcaed734bea9cbfc24409ed989"
        }
        for host in ("https://push2his.eastmoney.com", "https://push2delay.eastmoney.com", "https://push2.eastmoney.com"):
            try:
                url = host + "/api/qt/stock/kline/get?" + urllib.parse.urlencode(params)
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=18) as response:
                    payload = json.loads(response.read().decode("utf-8", "replace"))
                rows = (payload.get("data") or {}).get("klines") or []
                bars = []
                for row in rows:
                    a = row.split(",")
                    if len(a) < 5:
                        continue
                    close = float(a[2] or 0)
                    if close <= 0:
                        continue
                    bars.append({
                        "date": normalize_market_date(a[0]), "open": float(a[1] or close),
                        "close": close, "high": float(a[3] or close),
                        "low": float(a[4] or close)
                    })
                if len(bars) >= 700:
                    bars.sort(key=lambda x:x["date"])
                    valid, quality = validate_index_series(bars)
                    overlap = overlap_pct(bars)
                    if valid and overlap >= 95:
                        return code, bars[-10000:], "东方财富"
                    errors.append(code + " " + host + " overlap=" + str(round(overlap,1)) + "% quality=" + json.dumps(quality, ensure_ascii=False))
                else:
                    errors.append(code + " " + host + " bars=" + str(len(bars)))
            except Exception as exc:
                errors.append(code + " " + host + " " + str(exc))
        # Independent Tencent daily-bar fallback.
        try:
            symbol = "sh" + code
            param = ",".join((symbol, "day", "", "", "10000", "qfq"))
            url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + urllib.parse.urlencode({"param": param})
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=18) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
            node = ((payload.get("data") or {}).get(symbol) or {})
            rows = node.get("qfqday") or node.get("day") or []
            bars = []
            for row in rows:
                if isinstance(row, dict):
                    date = row.get("date") or row.get("day")
                    close = float(row.get("close") or 0)
                    op = float(row.get("open") or close)
                    high = float(row.get("high") or close)
                    low = float(row.get("low") or close)
                else:
                    if not isinstance(row, (list, tuple)) or len(row) < 5:
                        continue
                    date, op, close, high, low = row[:5]
                    op, close, high, low = float(op or close), float(close or 0), float(high or close), float(low or close)
                if close > 0:
                    bars.append({"date": normalize_market_date(date), "open": op, "close": close, "high": high, "low": low})
            if len(bars) >= 700:
                bars.sort(key=lambda x:x["date"])
                valid, quality = validate_index_series(bars)
                overlap = overlap_pct(bars)
                if valid and overlap >= 95:
                    return code, bars[-10000:], "腾讯财经"
                errors.append(code + " Tencent overlap=" + str(round(overlap,1)) + "% quality=" + json.dumps(quality, ensure_ascii=False))
            else:
                errors.append(code + " Tencent bars=" + str(len(bars)))
        except Exception as exc:
            errors.append(code + " Tencent " + str(exc))
        # Sina is a second independent fallback.
        try:
            symbol = "sh" + code
            url = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?" + urllib.parse.urlencode({
                "symbol": symbol, "scale": "240", "ma": "no", "datalen": "10000"
            })
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=18) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
            bars = []
            for row in payload if isinstance(payload, list) else []:
                close = float(row.get("close") or 0)
                if close > 0:
                    bars.append({
                        "date": normalize_market_date(row.get("day") or row.get("date")),
                        "open": float(row.get("open") or close), "close": close,
                        "high": float(row.get("high") or close), "low": float(row.get("low") or close)
                    })
            if len(bars) >= 700:
                bars.sort(key=lambda x:x["date"])
                valid, quality = validate_index_series(bars)
                overlap = overlap_pct(bars)
                if valid and overlap >= 95:
                    return code, bars[-10000:], "新浪财经"
                errors.append(code + " Sina overlap=" + str(round(overlap,1)) + "% quality=" + json.dumps(quality, ensure_ascii=False))
            else:
                errors.append(code + " Sina bars=" + str(len(bars)))
        except Exception as exc:
            errors.append(code + " Sina " + str(exc))
    raise RuntimeError("无法取得中证全指/上证指数有效历史日线：" + "；".join(errors[-12:]))


 
def validate_index_series(bars):
    ordered = sorted(bars, key=lambda x:x["date"])
    dates = [x["date"] for x in ordered]
    if len(ordered) < 700 or len(set(dates)) != len(dates):
        return False, {"bars":len(ordered),"uniqueDates":len(set(dates)),"reason":"short_or_duplicate_dates"}
    max_close_jump = 0.0
    max_overnight_gap = 0.0
    for i in range(1, len(ordered)):
        prev = float(ordered[i-1]["close"])
        cur = float(ordered[i]["close"])
        op = float(ordered[i]["open"])
        if prev <= 0 or cur <= 0 or op <= 0:
            return False, {"bars":len(ordered),"reason":"non_positive_price"}
        max_close_jump = max(max_close_jump, abs(cur/prev-1))
        max_overnight_gap = max(max_overnight_gap, abs(op/prev-1))
    quality = {
        "bars":len(ordered), "uniqueDates":len(set(dates)),
        "maxAbsDailyCloseChangePct":max_close_jump*100,
        "maxAbsOvernightGapPct":max_overnight_gap*100
    }
    return max_close_jump <= 0.12 and max_overnight_gap <= 0.12, quality


def benchmark_summary(bars, folds):
    by_date = {normalize_market_date(x.get("date")): x for x in bars}
    returns, coverage = [], []
    for fold in folds:
        available = [by_date[normalize_market_date(d)] for d in fold if normalize_market_date(d) in by_date]
        coverage.append(len(available)/len(fold)*100 if fold else 0.0)
        if not available or float(available[0]["open"]) <= 0:
            returns.append(None)
            continue
        first, last = available[0], available[-1]
        returns.append((float(last["close"]) / float(first["open"]) - 1) * 100)
    valid = [x for x in returns if x is not None]
    compounded = (math.prod(1 + x / 100 for x in valid) - 1) * 100 if valid else None
    annualized = ((1 + compounded / 100) ** (252 / (WINDOW_DAYS * len(valid))) - 1) * 100 if valid and compounded is not None and compounded > -100 else None
    return {
        "foldReturnsPct": returns, "foldCoveragePct": coverage,
        "coveragePct": avg(coverage), "meanReturnPct": avg(valid),
        "compoundedReturnPct": compounded, "annualizedReturnPct": annualized
    }


def make_features(items):
    out = {}
    for item in items:
        bars = sorted(item.get("history") or [], key=lambda x: normalize_market_date(x.get("date")))
        c = [float(x["close"]) for x in bars]
        h = [float(x.get("high", x["close"])) for x in bars]
        l = [float(x.get("low", x["close"])) for x in bars]
        v = [float(x.get("volume", 0) or 0) for x in bars]
        turnover = [float(x.get("turnover", 0) or 0) for x in bars]
        rows = {}
        for i, bar in enumerate(bars):
            def ma(n, end=i):
                return avg(c[end-n+1:end+1]) if end >= n-1 else None
            def ret(n):
                return (c[i] / c[i-n] - 1) * 100 if i >= n and c[i-n] > 0 else None
            trs = []
            for k in range(max(1, i-13), i+1):
                pc = c[k-1]
                trs.append(max(h[k]-l[k], abs(h[k]-pc), abs(l[k]-pc)))
            gains, losses = [], []
            for k in range(max(1, i-1), i+1):
                delta = c[k]-c[k-1]
                gains.append(max(delta, 0))
                losses.append(max(-delta, 0))
            gain, loss = sum(gains), sum(losses)
            rsi2 = 100 * gain / (gain + loss) if gain + loss else 50
            turnover20 = avg(turnover[i-19:i+1]) if i >= 19 else None
            turnover_prev40 = avg(turnover[i-59:i-19]) if i >= 59 else None
            turnover_accel = turnover20/turnover_prev40 if turnover_prev40 and turnover_prev40 > 0 else None
            returns20 = [(c[k]/c[k-1]-1)*100 for k in range(max(1, i-19), i+1)]
            returns20_mean = avg(returns20)
            vol20 = math.sqrt(avg([(x-returns20_mean)**2 for x in returns20])) if len(returns20) == 20 else None
            returns252 = [(c[j]/c[j-1]-1)*100 for j in range(max(1, i-251), i+1)]
            returns252_mean = avg(returns252)
            vol252 = math.sqrt(avg([(x-returns252_mean)**2 for x in returns252])) if len(returns252) == 252 else None
            rows[normalize_market_date(bar.get("date"))] = {
                "bar": bar, "i": i, "close": c[i], "prev_close": c[i-1] if i else None,
                "ma5": ma(5), "ma10": ma(10), "ma20": ma(20), "ma60": ma(60),
                "ma200": ma(200),
                "prev_high55": max(h[i-55:i]) if i >= 55 else None,
                "ma20_prev5": ma(20, i-5), "ma60_prev10": ma(60, i-10),
                "r3": ret(3), "r5": ret(5), "r10": ret(10), "r20": ret(20), "r60": ret(60), "r252": ret(252), "r21": ret(21),
                "atr14": avg(trs) if len(trs) == 14 else None,
                "rsi2": rsi2,
                "prev_high20": max(h[i-20:i]) if i >= 20 else None,
                "prev_low10": min(l[i-10:i]) if i >= 10 else None,
                "volume_ratio20": (v[i] / avg(v[i-20:i])) if i >= 20 and avg(v[i-20:i]) else None,
                "turnover20": turnover20, "turnoverAccel3m": turnover_accel,
                "vol20": vol20, "vol252": vol252,
                "ma20_distance_pct": (c[i]/ma(20)-1)*100 if ma(20) else None,
                "atr_pct": (avg(trs)/c[i]*100) if len(trs)==14 and c[i] else None,
                "prev": bars[i-1] if i else None
            }
        out[item["code"]] = rows
    return out


def make_market_features(bars):
    c = [float(x["close"]) for x in bars]
    result = {}
    for i, bar in enumerate(bars):
        ma20 = avg(c[i-19:i+1]) if i >= 19 else None
        ma60 = avg(c[i-59:i+1]) if i >= 59 else None
        ma20_prev = avg(c[i-20:i]) if i >= 20 else None
        result[normalize_market_date(bar.get("date"))] = {
            "close": c[i], "ma20": ma20, "ma60": ma60,
            "r5": (c[i]/c[i-5]-1)*100 if i >= 5 else None,
            "r20": (c[i]/c[i-20]-1)*100 if i >= 20 else None,
            "r60": (c[i]/c[i-60]-1)*100 if i >= 60 else None,
            "above20x2": bool(ma20 and i >= 20 and c[i] > ma20 and c[i-1] > avg(c[i-20:i])),
            "below20x2": bool(ma20 and i >= 20 and c[i] < ma20 and c[i-1] < avg(c[i-20:i])),
            "ma20_rising": bool(ma20 and ma20_prev and ma20 > ma20_prev)
        }
    return result


def signal_score(f, family, m, outlier_upper, outlier_lower):
    required = ("ma20", "ma60", "ma60_prev10", "ma20_prev5", "ma5", "r5", "r20", "r60", "atr14", "rsi2")
    if not f or any(f.get(k) is None for k in required):
        return None
    c = f["close"]
    # Point-in-time exclusion: only trailing 60-session return known at signal close.
    if f["r60"] >= outlier_upper or f["r60"] <= outlier_lower:
        return None
    if family == "trend":
        if not (c > f["ma20"] > f["ma60"] and f["ma20"] > f["ma20_prev5"] and f["r20"] > 0 and f["r60"] > 0):
            return None
        return 0.45*f["r20"] + 0.35*f["r60"] + 0.20*f["r5"]
    if family == "breakout":
        if f["prev_high20"] is None or not (c > f["prev_high20"] and c > f["ma60"] and f["ma60"] > f["ma60_prev10"]):
            return None
        return 100*(c/f["prev_high20"]-1) + 0.35*f["r20"] + 0.25*f["r60"]
    if family == "volume_breakout":
        if f["prev_high20"] is None or f["volume_ratio20"] is None:
            return None
        if not (c > f["prev_high20"] and f["volume_ratio20"] >= 1.5 and c > f["ma60"] and f["ma60"] > f["ma60_prev10"]):
            return None
        return 100*(c/f["prev_high20"]-1) + 0.25*f["r20"] + 0.20*f["r60"] + 2.0*math.log(max(f["volume_ratio20"], 1.0))
    if family == "reversal":
        if not (c > f["ma60"] and f["r5"] < -1.5 and f["rsi2"] <= 20 and c < f["ma5"]):
            return None
        return -f["r5"] + (20-f["rsi2"])*0.08
    if family == "residual":
        if not m or m.get("broad_r20") is None or m.get("broad_r60") is None:
            return None
        ex20, ex60 = f["r20"]-m["broad_r20"], f["r60"]-m["broad_r60"]
        if not (c > f["ma20"] and f["ma20"] > f["ma20_prev5"] and ex20 > 0 and ex60 > 0):
            return None
        return 0.55*ex20 + 0.45*ex60
    if family == "dual_momentum":
        if not (c > f["ma60"] and f["r20"] > 0 and f["r60"] > 0):
            return None
        return 0.35*f["r20"] + 0.65*f["r60"]
    if family == "pullback_trend":
        d = f.get("ma20_distance_pct")
        if d is None or not (c > f["ma60"] and f["ma20"] > f["ma60"] and f["ma20"] > f["ma20_prev5"] and f["r60"] > 0 and -6 <= f["r5"] <= 2.5 and -3.5 <= d <= 2.0 and f["rsi2"] <= 60):
            return None
        return 0.50*f["r60"] + 0.30*f["r20"] + 0.20*max(-f["r5"], 0) - 0.35*abs(d)
    if family == "volatility_adjusted":
        vol = f.get("vol20")
        if not vol or not (c > f["ma20"] > f["ma60"] and f["ma20"] > f["ma20_prev5"] and f["r20"] > 1 and f["r60"] > 0):
            return None
        return (0.40*f["r20"] + 0.60*f["r60"]) / max(vol, 0.5)
    if family == "low_vol_trend":
        vol = f.get("vol20")
        if vol is None or not (c > f["ma20"] > f["ma60"] and f["ma20"] > f["ma20_prev5"] and f["r20"] > 0 and f["r60"] > 0 and vol <= 4.5):
            return None
        return 0.35*f["r20"] + 0.65*f["r60"] - 0.50*vol
    if family == "weekly_reversal":
        if not (c > f["ma60"] and f["r20"] > 0 and -9 <= f["r5"] <= -2 and f["rsi2"] <= 25 and c < f["ma5"]):
            return None
        return -f["r5"] + 0.12*(25-f["rsi2"]) + 0.15*f["r20"]
    if family == "residual_reversal":
        if not m or m.get("broad_r5") is None or not (c > f["ma60"] and f["r60"] > 0):
            return None
        residual5 = f["r5"] - m["broad_r5"]
        if not (-8 <= residual5 <= -1.5 and f["rsi2"] <= 45):
            return None
        return -residual5 + 0.10*(45-f["rsi2"]) + 0.10*f["r60"]
    if family == "momentum_skip5":
        if not (c > f["ma60"] and f["r20"] > 0 and f["r60"] > 0 and f["r20"] > f["r5"] and f["ma20"] > f["ma20_prev5"]):
            return None
        return 0.55*f["r60"] + 0.45*f["r20"] - 0.15*max(f["r5"], 0)
    if family == "turnover_ordering":
        accel = f.get("turnoverAccel3m")
        if accel is None or not (c > f["ma20"] > f["ma60"] and f["r20"] > 0 and f["r60"] > 0 and 1.15 <= accel <= 5.0 and f["r5"] <= 12):
            return None
        return 0.40*f["r20"] + 0.40*f["r60"] + 2.0*math.log(accel) - 0.15*max(f["r5"], 0)
    if family == "ma_crossover":
        if f.get("ma200") is None or not (c > f["ma20"] > f["ma60"] > f["ma200"] and f["r20"] > 0 and f["ma20"] > f["ma20_prev5"]):
            return None
        return 0.45*f["r20"] + 0.35*f["r60"] + 0.20*f["r5"]
    if family == "donchian55":
        if f.get("prev_high55") is None or not (c > f["prev_high55"] and c > f["ma60"] and f["ma60"] > f["ma60_prev10"]):
            return None
        return 100*(c/f["prev_high55"]-1) + 0.35*f["r20"] + 0.25*f["r60"]
    if family == "high52_momentum":
        if f.get("prev_high55") is None or not (c > f["ma60"] and c > f["ma20"] and f["r20"] > 0 and f["r60"] > 0):
            return None
        distance = c/f["prev_high55"]
        if distance < 0.85:
            return None
        return 0.35*f["r20"] + 0.45*f["r60"] + 20*distance
    if family == "volatility_breakout":
        ratio, atrp = f.get("volume_ratio20"), f.get("atr_pct")
        if f.get("prev_high20") is None or ratio is None or atrp is None:
            return None
        if not (c > f["prev_high20"] and ratio >= 1.2 and c > f["ma20"] > f["ma60"] and atrp <= 8):
            return None
        return 100*(c/f["prev_high20"]-1) + 0.30*f["r20"] + 0.20*f["r60"] + math.log(max(ratio,1))
    if family == "rsi2_mean_reversion":
        if not (c > f["ma60"] and f["rsi2"] <= 10 and f["r5"] < -2 and c < f["ma5"]):
            return None
        return (10-f["rsi2"])*0.15 - f["r5"]*0.7 + 0.15*max(f["r20"],0)
    if family == "relative_strength_trend":
        if not m or m.get("broad_r20") is None or m.get("broad_r60") is None:
            return None
        ex20, ex60 = f["r20"]-m["broad_r20"], f["r60"]-m["broad_r60"]
        if not (c > f["ma20"] > f["ma60"] and f["ma20"] > f["ma20_prev5"] and ex20 > 0 and ex60 > 0):
            return None
        return 0.35*ex20 + 0.65*ex60
    # External strategy-library adaptations from QuantConnect public library.
    # Long-only daily-bar adaptations; not exact reproductions of original
    # short-selling or intraday implementations.
    if family == "qc_momentum_12m_skip21":
        if f.get("r252") is None or f.get("r21") is None:
            return None
        momentum_12_1 = f["r252"] - f["r21"]
        if not (c > f["ma200"] and momentum_12_1 > 0):
            return None
        return momentum_12_1
    if family == "qc_short_term_reversal_21d":
        if f.get("r21") is None or not (c > f["ma60"] and f["r21"] < 0):
            return None
        return -f["r21"]
    if family == "qc_low_vol_252d":
        vol = f.get("vol252")
        if vol is None or not (c > f["ma60"]):
            return None
        return -vol
    if family == "qc_momentum_volume":
        ratio = f.get("volume_ratio20")
        if ratio is None or not (c > f["ma20"] and f["r20"] > 0 and ratio >= 1.0):
            return None
        return f["r20"] * math.log(max(ratio, 1.0))
    return None


def market_allowed(m, mode):
    if mode == "none":
        return True
    if not m:
        return False
    if mode == "ma20":
        return bool(m.get("above20x2"))
    if mode == "ma20ma60":
        return bool(m.get("above20x2") and m.get("ma20_rising") and m.get("close", 0) > (m.get("ma60") or float("inf")))
    if mode == "broad_ma20":
        return bool(m.get("broad_above20x2"))
    if mode == "broad_ma20ma60":
        return bool(m.get("broad_above20x2") and m.get("broad_ma20_rising") and m.get("broad_close", 0) > (m.get("broad_ma60") or float("inf")))
    if mode == "both":
        return bool(m.get("above20x2") and m.get("broad_above20x2"))
    return False


def simulate(dates, features, market, cfg, sell_fee):
    cash = 1.0
    positions = {}
    pending_sells = set()
    pending_buys = []
    peak_equity = 1.0
    max_dd = 0.0
    trades = []
    curve = []
    daily_returns = []
    previous_equity = 1.0

    def sell(code, pos, fill):
        nonlocal cash
        cash += pos["shares"] * fill * (1-sell_fee)
        trades.append(fill/pos["entry"]*(1-BUY_FEE)*(1-sell_fee)-1)
        positions.pop(code, None)
        pending_sells.discard(code)

    max_positions = int(cfg.get("max_positions", MAX_POSITIONS))
    for day in dates:
        today = {code: rows.get(day) for code, rows in features.items()}
        # Prior-close instructions execute at the next open.
        for code in list(pending_sells):
            pos, f = positions.get(code), today.get(code)
            if pos and f:
                sell(code, pos, float(f["bar"]["open"]))

        # Buys from yesterday's close are filled at today's open.
        for candidate in pending_buys:
            code = candidate["code"]
            if code in positions or len(positions) >= max_positions:
                continue
            f = today.get(code)
            if not f or cash <= 0:
                continue
            op = float(f["bar"]["open"])
            eq_open = cash + sum(p["shares"]*p["last_close"] for p in positions.values())
            sizing = cfg.get("sizing", "equal25")
            if cfg.get("position_weight") is not None:
                target_weight = float(cfg["position_weight"])
            elif sizing == "cap15":
                target_weight = 0.15
            elif sizing == "cap30":
                target_weight = 0.30
            elif sizing in ("risk006_cap15", "risk006_uncapped"):
                stop_fraction = (2.5*float(candidate["atr_signal"] or op*0.03)/op) if cfg["stop"] == "atr2.5" else float(cfg["stop"])
                risk_weight = 0.006/max(stop_fraction, 0.03)
                target_weight = min(0.15, risk_weight) if sizing == "risk006_cap15" else risk_weight
            else:
                target_weight = 1/max_positions
            budget = min(cash, eq_open*target_weight)
            if op <= 0 or budget <= 0:
                continue
            shares = budget*(1-BUY_FEE)/op
            cash -= budget
            positions[code] = {
                "shares": shares, "entry": op, "peak": op, "entry_date": day,
                "hold": 0, "last_close": op, "atr_entry": float(candidate["atr_signal"] or op*0.03)
            }
        pending_buys = []

        # Update end-of-day holding age, close marks and trailing peaks.
        for code in list(positions):
            pos, f = positions[code], today.get(code)
            if not f:
                continue
            if pos["entry_date"] != day:
                if cfg["stop"] == "atr2.5":
                    stop = max(pos["entry"]-2.5*pos["atr_entry"], pos["peak"]-2.5*pos["atr_entry"])
                else:
                    pct = float(cfg["stop"])
                    stop = max(pos["entry"]*(1-pct), pos["peak"]*(1-pct))
                b = f["bar"]
                op, low = float(b["open"]), float(b["low"])
                fill = op if op <= stop else (stop if low <= stop else None)
                if fill is not None:
                    sell(code, pos, fill)
                    continue
                pos["hold"] += 1
            pos["last_close"] = float(f["bar"]["close"])
            pos["peak"] = max(pos["peak"], pos["last_close"])

        equity = cash + sum(p["shares"]*p["last_close"] for p in positions.values())
        peak_equity = max(peak_equity, equity)
        max_dd = max(max_dd, (peak_equity-equity)/peak_equity if peak_equity else 0)
        curve.append(equity)
        daily_returns.append(equity / previous_equity - 1 if previous_equity else 0.0)
        previous_equity = equity

        # Exit logic is evaluated after close; execution is no earlier than next open.
        for code, pos in list(positions.items()):
            f = today.get(code)
            if not f or not f["prev"]:
                continue
            exit_now = pos["hold"] >= cfg["max_hold"]
            if cfg["family"] in ("reversal", "weekly_reversal", "residual_reversal"):
                exit_now = exit_now or (f["close"] > f["ma5"] or f["rsi2"] >= 60)
            elif cfg["family"] == "breakout":
                exit_now = exit_now or (f["prev_low10"] is not None and f["close"] < f["prev_low10"]) or (f["close"] < f["ma20"])
            else:
                prevf = features[code].get(f["prev"]["date"])
                exit_now = exit_now or bool(prevf and f["ma10"] and prevf["ma10"] and f["close"] < f["ma10"] and f["prev_close"] < prevf["ma10"])
            if exit_now:
                pending_sells.add(code)

        m = market.get(day)
        if cfg["regime_exit"] and m and m.get("broad_below20x2"):
            pending_sells.update(positions.keys())
        planned_sells = sum(1 for code in pending_sells if code in positions)
        available_slots = min(MAX_POSITIONS, MAX_POSITIONS-len(positions)+planned_sells)
        if available_slots > 0 and market_allowed(m, cfg["market"]):
            candidates = []
            for code, rows in features.items():
                if code in positions:
                    continue
                f = rows.get(day)
                score = signal_score(f, cfg["family"], m, cfg["outlierUpper60Pct"], cfg["outlierLower60Pct"])
                if score is not None:
                    candidates.append((score, code, f.get("atr14")))
            candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
            pending_buys = [{"code": code, "atr_signal": atr} for _, code, atr in candidates[:available_slots]]

    # Liquidate at the last available close for comparable fold accounting.
    for code, pos in list(positions.items()):
        sell(code, pos, pos["last_close"])
    # Include end-of-window liquidation costs in final equity, drawdown and Sharpe series.
    if curve:
        peak_equity = max(peak_equity, cash)
        max_dd = max(max_dd, (peak_equity-cash)/peak_equity if peak_equity else 0.0)
        curve[-1] = cash
        prior_equity = curve[-2] if len(curve) > 1 else 1.0
        daily_returns[-1] = cash/prior_equity-1 if prior_equity else 0.0
    ret = (cash-1)*100
    return {
        "returnPct": ret, "maxDrawdownPct": max_dd*100,
        "trades": len(trades),
        "winRatePct": sum(x>0 for x in trades)/len(trades)*100 if trades else None,
        "equityEnd": cash, "equityCurve": curve, "dailyReturns": daily_returns
    }


def summarize(rows):
    rs = [x["returnPct"] for x in rows]
    dds = [x["maxDrawdownPct"] for x in rows]
    daily = [r for x in rows for r in x.get("dailyReturns", [])]
    daily_sd = statistics.pstdev(daily) if len(daily) > 1 else 0.0
    compounded = (math.prod(1+x/100 for x in rs)-1)*100 if rs else None
    annualized = ((1+compounded/100)**(252/(WINDOW_DAYS*len(rows)))-1)*100 if compounded is not None and compounded > -100 else None
    return {
        "folds": len(rows), "meanReturnPct": avg(rs),
        "medianReturnPct": sorted(rs)[len(rs)//2] if rs else None,
        "compoundedReturnPct": compounded, "annualizedReturnPct": annualized,
        "sharpe252": (avg(daily)/daily_sd*math.sqrt(252)) if daily_sd > 0 else None,
        "positiveFoldsPct": sum(x>0 for x in rs)/len(rs)*100 if rs else 0,
        "meanMaxDrawdownPct": avg(dds),
        "maxFoldDrawdownPct": max(dds) if dds else None,
        "trades": sum(x["trades"] for x in rows),
        "winRatePct": avg([x["winRatePct"] for x in rows if x["winRatePct"] is not None])
    }


def summarize_continuous(run, trading_days):
    """Summarize one uninterrupted simulation; unlike fold summaries, cash is not reset."""
    ret = run["returnPct"]
    daily = run.get("dailyReturns") or []
    sd = statistics.pstdev(daily) if len(daily) > 1 else 0.0
    n = max(1, len(trading_days))
    annualized = ((1 + ret/100) ** (252/n) - 1) * 100 if ret > -100 else None
    return {
        "tradingDays": len(trading_days), "returnPct": ret,
        "annualizedReturnPct": annualized, "maxDrawdownPct": run["maxDrawdownPct"],
        "sharpe252": avg(daily)/sd*math.sqrt(252) if sd > 0 else None,
        "trades": run["trades"], "winRatePct": run["winRatePct"]
    }


def optimize(label, items, market_bars, broad_bars, broad_code, is_etf):
    global BUY_FEE
    market = make_market_features(market_bars)
    broad = make_market_features(broad_bars)
    for day, m in market.items():
        b = broad.get(day)
        if b:
            m["broad_close"] = b["close"]
            m["broad_ma20"] = b["ma20"]
            m["broad_ma60"] = b["ma60"]
            m["broad_ma20_rising"] = b["ma20_rising"]
            m["broad_above20x2"] = b["above20x2"]
            m["broad_below20x2"] = b["below20x2"]
            m["broad_r5"] = b["r5"]
            m["broad_r20"] = b["r20"]
            m["broad_r60"] = b["r60"]
    features = make_features(items)
    calendar = [normalize_market_date(x.get("date")) for x in market_bars]
    n_windows = min(WINDOWS, len(calendar)//WINDOW_DAYS)
    start = len(calendar)-n_windows*WINDOW_DAYS
    folds = [calendar[start+i*WINDOW_DAYS:start+(i+1)*WINDOW_DAYS] for i in range(n_windows)]
    outlier_upper, outlier_lower = (50, -30) if is_etf else (80, -40)
    configs = []
    threshold_pairs = ([(50, -25), (80, -40), (120, -50)] if not is_etf else [(30, -20), (50, -30), (80, -40)])
    for family in FAMILIES:
        for upper, lower in threshold_pairs:
            for hold in HOLD_PERIODS:
                for stop in ("0.06", "0.08", "0.10", "atr2.5"):
                    for market_mode in MARKET_MODES:
                        for regime_exit in (False, True):
                            configs.append({
                                "family": family, "max_hold": hold, "stop": stop, "outlierUpper60Pct": upper, "outlierLower60Pct": lower,
                                "market": market_mode, "regime_exit": regime_exit
                            })
    sell_fee = SELL_FEE_ETF if is_etf else SELL_FEE_STOCK
    evaluated = []
    train_n = max(1, n_windows//2)
    val_n = max(1, (n_windows-train_n)//2)
    for config_n, cfg in enumerate(configs, 1):
        actual_cfg = dict(cfg)
        actual_cfg["family"] = cfg["family"]
        results = [simulate(days, features, market, actual_cfg, sell_fee) for days in folds]
        train = summarize(results[:train_n])
        validation = summarize(results[train_n:train_n+val_n])
        holdout = summarize(results[train_n+val_n:])
        tr_obj = (train["meanReturnPct"] if train["meanReturnPct"] is not None else -999) - 0.80*(train["meanMaxDrawdownPct"] or 0) - 0.15*(train["maxFoldDrawdownPct"] or 0) + 0.20*train["positiveFoldsPct"]
        va_obj = (validation["meanReturnPct"] if validation["meanReturnPct"] is not None else -999) - 0.80*(validation["meanMaxDrawdownPct"] or 0) - 0.15*(validation["maxFoldDrawdownPct"] or 0) + 0.20*validation["positiveFoldsPct"]
        objective = tr_obj + 0.75*va_obj
        evaluated.append({
            "config": cfg, "train": train, "validation": validation, "holdout": holdout,
            "all": summarize(results), "objective": objective,
            "folds": [{"start": folds[i][0], "end": folds[i][-1],
                       "role": "train" if i < train_n else ("validation" if i < train_n+val_n else "final_holdout"),
                       **results[i]} for i in range(n_windows)]
        })
        if config_n % 200 == 0:
            print(label, "optimized", config_n, "of", len(configs), flush=True)
    evaluated.sort(key=lambda x:x["objective"], reverse=True)
    best = evaluated[0]
    family_summary = {}
    for family in FAMILIES:
        group = [x for x in evaluated if x["config"]["family"] == family]
        family_summary[family] = {
            "configCount": len(group),
            "meanTrainReturnPct": avg([x["train"]["meanReturnPct"] for x in group]),
            "meanValidationReturnPct": avg([x["validation"]["meanReturnPct"] for x in group]),
            "meanHoldoutReturnPct": avg([x["holdout"]["meanReturnPct"] for x in group]),
            "validationPositiveConfigPct": sum(x["validation"]["meanReturnPct"]>0 for x in group)/len(group)*100,
            "holdoutPositiveConfigPct": sum(x["holdout"]["meanReturnPct"]>0 for x in group)/len(group)*100
        }
    market_benchmark = benchmark_summary(market_bars, folds)
    broad_benchmark = benchmark_summary(broad_bars, folds)
    prequalified = [
        x for x in evaluated
        if x["train"]["meanReturnPct"] > 0
        and x["train"]["positiveFoldsPct"] >= 60
        and x["train"]["meanMaxDrawdownPct"] <= 18
        and x["train"]["maxFoldDrawdownPct"] <= 25
        and x["validation"]["meanReturnPct"] > 0
        and x["validation"]["positiveFoldsPct"] >= 50
        and x["validation"]["meanMaxDrawdownPct"] <= 15
        and x["validation"]["maxFoldDrawdownPct"] <= 20
    ]
    prequalified.sort(key=lambda x: x["objective"], reverse=True)
    selected = prequalified[0] if prequalified else None
    # Re-test position sizing only on candidates already ranked by train+validation.
    sizing_bases = prequalified[:5] if prequalified else evaluated[:5]
    sizing_results = []
    for base in sizing_bases:
        for sizing_mode in ("equal25", "cap15", "risk006_cap15", "risk006_uncapped"):
            sized_cfg = dict(base["config"])
            sized_cfg["sizing"] = sizing_mode
            sized_runs = [simulate(days, features, market, sized_cfg, sell_fee) for days in folds]
            st = summarize(sized_runs[:train_n])
            sv = summarize(sized_runs[train_n:train_n+val_n])
            sh = summarize(sized_runs[train_n+val_n:])
            st_obj = (st["meanReturnPct"] if st["meanReturnPct"] is not None else -999) - 0.80*(st["meanMaxDrawdownPct"] or 0) - 0.15*(st["maxFoldDrawdownPct"] or 0) + 0.20*st["positiveFoldsPct"]
            sv_obj = (sv["meanReturnPct"] if sv["meanReturnPct"] is not None else -999) - 0.80*(sv["meanMaxDrawdownPct"] or 0) - 0.15*(sv["maxFoldDrawdownPct"] or 0) + 0.20*sv["positiveFoldsPct"]
            sizing_results.append({
                "config": sized_cfg, "train": st, "validation": sv, "holdout": sh,
                "objective": st_obj + 0.75*sv_obj
            })
    sizing_results.sort(key=lambda x: x["objective"], reverse=True)
    sizing_prequalified = [
        x for x in sizing_results
        if x["train"]["meanReturnPct"] > 0 and x["train"]["positiveFoldsPct"] >= 60
        and x["train"]["meanMaxDrawdownPct"] <= 18 and x["train"]["maxFoldDrawdownPct"] <= 25
        and x["validation"]["meanReturnPct"] > 0 and x["validation"]["positiveFoldsPct"] >= 50
        and x["validation"]["meanMaxDrawdownPct"] <= 15 and x["validation"]["maxFoldDrawdownPct"] <= 20
    ]
    if sizing_prequalified:
        selected = sizing_prequalified[0]
    best_by_sizing_mode = {}
    for mode in ("equal25", "cap15", "risk006_cap15", "risk006_uncapped"):
        all_group = [x for x in sizing_results if x["config"].get("sizing") == mode]
        qualified_group = [x for x in sizing_prequalified if x["config"].get("sizing") == mode]
        candidate = max(qualified_group or all_group, key=lambda x: x["objective"]) if all_group else None
        if candidate:
            holdout_dates = [day for fold in folds[train_n+val_n:] for day in fold]
            continuous_run = simulate(holdout_dates, features, market, candidate["config"], sell_fee)
            continuous = summarize_continuous(continuous_run, holdout_dates)
            h = candidate["holdout"]
            train_pass = bool(
                candidate["train"]["meanReturnPct"] > 0
                and candidate["train"]["positiveFoldsPct"] >= 60
                and candidate["train"]["meanMaxDrawdownPct"] <= 18
                and candidate["train"]["maxFoldDrawdownPct"] <= 25
            )
            validation_pass = bool(
                candidate["validation"]["meanReturnPct"] > 0
                and candidate["validation"]["positiveFoldsPct"] >= 50
                and candidate["validation"]["meanMaxDrawdownPct"] <= 15
                and candidate["validation"]["maxFoldDrawdownPct"] <= 20
            )
            fold_holdout_pass = bool(
                h["meanReturnPct"] > 0 and h["positiveFoldsPct"] >= 66.0
                and h["meanMaxDrawdownPct"] <= 12 and h["maxFoldDrawdownPct"] <= 16
                and h["trades"] >= 10
            )
            continuous_pass = bool(
                continuous["returnPct"] > 0
                and (continuous["annualizedReturnPct"] or 0) >= 20
                and (continuous["sharpe252"] or 0) >= 1.5
                and continuous["maxDrawdownPct"] <= 12
                and continuous["trades"] >= 10
            )
            best_by_sizing_mode[mode] = {
                "config": candidate["config"], "train": candidate["train"],
                "validation": candidate["validation"], "holdout": candidate["holdout"],
                "continuousHoldout": continuous,
                "qualificationPass": bool(train_pass and validation_pass),
                "foldHoldoutPass": fold_holdout_pass,
                "continuousHoldoutPass": continuous_pass,
                "holdoutPass": bool(fold_holdout_pass and continuous_pass),
                "promoted": bool(train_pass and validation_pass and fold_holdout_pass and continuous_pass)
            }
    # Cost sensitivity on the selected cap15 candidate; never used to rank or retune it.
    cost_stress = {}
    stress_candidate = best_by_sizing_mode.get("cap15")
    if stress_candidate:
        holdout_dates = [day for fold in folds[train_n+val_n:] for day in fold]
        base_buy_fee = BUY_FEE
        for multiplier in (1.0, 1.5, 2.0):
            BUY_FEE = base_buy_fee * multiplier
            stressed_run = simulate(holdout_dates, features, market, stress_candidate["config"], sell_fee*multiplier)
            cost_stress[str(multiplier)+"x"] = summarize_continuous(stressed_run, holdout_dates)
        BUY_FEE = base_buy_fee
    # Promotion uses only training/validation to choose the cap15 candidate;
    # the continuous final holdout is a sealed pass/fail check, never a ranking input.
    selected = best_by_sizing_mode.get("cap15")
    if selected and not selected["qualificationPass"]:
        selected = None
    robust = bool(selected and selected["promoted"])
    return {
        "universe": label, "asOf": calendar[-1], "start": folds[0][0], "end": folds[-1][-1],
        "universeCount": len(items), "marketBars": len(market_bars),
        "marketDateRange": [market_bars[0]["date"], market_bars[-1]["date"]],
        "broadDateRange": [broad_bars[0]["date"], broad_bars[-1]["date"]],
        "broadCalendarCoveragePct": sum(1 for bar in market_bars if bar["date"] in {b["date"] for b in broad_bars})/len(market_bars)*100,
        "historyBarsMin": min(len(x.get("history") or []) for x in items),
        "historyBarsMedian": sorted(len(x.get("history") or []) for x in items)[len(items)//2],
        "windows": [{"start": f[0], "end": f[-1], "days": len(f),
                     "role": "train" if i < train_n else ("validation" if i < train_n+val_n else "final_holdout")}
                    for i,f in enumerate(folds)],
        "configsTested": len(configs), "outlierFilter60Session": {"testedStockPairs":[[50,-25],[80,-40],[120,-50]],"testedEtfPairs":[[30,-20],[50,-30],[80,-40]],"appliedTo":"new entry candidates only"}, "marketBenchmark588110": market_benchmark, "broadMarketBenchmark": {"indexCode": broad_code, "indexName": "中证全指" if broad_code == "000985" else "上证指数", **broad_benchmark}, "familySummary": family_summary,
        "outlierThresholdSensitivity": {"testedPairs": threshold_pairs, "selectionUsesTrainValidationOnly": True},
        "bestOverallByTrainValidation": best,
        "prequalifiedCount": len(prequalified),
        "sizingPrequalifiedCount": len(sizing_prequalified),
        "costStressSensitivity": cost_stress,
        "positionSizingSensitivity": {
            "testedModes": ["equal25", "cap15", "risk006_cap15", "risk006_uncapped"],
            "baseConfigsTested": len(sizing_bases),
            "bestByMode": best_by_sizing_mode,
            "allCandidates": [{
                "config": x["config"],
                "train": {"meanReturnPct": x["train"]["meanReturnPct"], "compoundedReturnPct": x["train"]["compoundedReturnPct"], "annualizedReturnPct": x["train"]["annualizedReturnPct"], "positiveFoldsPct": x["train"]["positiveFoldsPct"], "meanMaxDrawdownPct": x["train"]["meanMaxDrawdownPct"], "maxFoldDrawdownPct": x["train"]["maxFoldDrawdownPct"]},
                "validation": {"meanReturnPct": x["validation"]["meanReturnPct"], "compoundedReturnPct": x["validation"]["compoundedReturnPct"], "annualizedReturnPct": x["validation"]["annualizedReturnPct"], "positiveFoldsPct": x["validation"]["positiveFoldsPct"], "meanMaxDrawdownPct": x["validation"]["meanMaxDrawdownPct"], "maxFoldDrawdownPct": x["validation"]["maxFoldDrawdownPct"]},
                "holdout": {"meanReturnPct": x["holdout"]["meanReturnPct"], "compoundedReturnPct": x["holdout"]["compoundedReturnPct"], "annualizedReturnPct": x["holdout"]["annualizedReturnPct"], "sharpe252": x["holdout"]["sharpe252"], "positiveFoldsPct": x["holdout"]["positiveFoldsPct"], "meanMaxDrawdownPct": x["holdout"]["meanMaxDrawdownPct"], "maxFoldDrawdownPct": x["holdout"]["maxFoldDrawdownPct"], "trades": x["holdout"]["trades"]}
            } for x in sizing_results]
        },
        "selectedByTrainValidation": selected,
        "top5ByTrainValidation": evaluated[:5],
        "top5Prequalified": prequalified[:5],
        "promoted": selected if robust else None,
        "status": "ROBUST_HOLDOUT_PASS" if robust else "NO_ROBUST_HOLDOUT_PASS",
        "executionAssumptions": {
            "signalTiming": "收盘后计算，下一交易日开盘成交",
            "tPlusOne": "买入当日不可卖出；次一交易日起允许止损/卖出",
            "positions": "最多4只；比较等权25%、单只上限15%、风险预算0.6%且有/无单只15%上限；risk006_uncapped仅受可用现金和最多4只约束",
            "costs": "股票买入单边0.125%、卖出0.175%；ETF买卖单边0.125%，已将佣金与滑点合并估算",
            "stop": "固定百分比追踪止损或使用信号收盘日已知ATR14的2.5倍追踪止损",
            "relativeStrengthBenchmark": "中证全指000985；若不可用则上证指数000001",
            "marketFilterComparison": "588110、宽基指数及双重过滤分别比较；风险切换退出仍按588110双日跌破MA20触发",
            "limitations": "当前池是现存股票/ETF池，未含退市证券的历史全量样本；未按历史ST标签/停复牌/涨跌停逐笔模拟；不等于可成交实盘成绩。"
        }
    }


def benchmark_continuous(bars, dates):
    by_date = {normalize_market_date(x.get("date")): x for x in bars}
    selected = [by_date[normalize_market_date(d)] for d in dates if normalize_market_date(d) in by_date]
    selected.sort(key=lambda x:x["date"])
    coverage = len(selected)/len(dates)*100 if dates else 0.0
    if coverage < 95 or not selected or float(selected[0]["open"]) <= 0:
        return {"returnPct": None, "annualizedReturnPct": None, "maxDrawdownPct": None, "tradingDays": len(selected), "coveragePct":coverage, "dataQualityPass": False}
    base = float(selected[0]["open"])
    curve = [1.0] + [float(x["close"])/base for x in selected]
    peak, max_dd = 1.0, 0.0
    daily, gaps, boundary_gaps = [], [], []
    max_close_jump, max_gap = 0.0, 0.0
    for i in range(1, len(curve)):
        daily.append(curve[i]/curve[i-1]-1 if curve[i-1] else 0.0)
        peak = max(peak, curve[i])
        max_dd = max(max_dd, (peak-curve[i])/peak if peak else 0.0)
        close_jump = daily[-1]*100
        max_close_jump = max(max_close_jump, abs(close_jump))
        # i=1 is the first day's open-to-close return; overnight gaps start on day 2.
        if i > 1:
            day_index = i-1
            prev_close = float(selected[day_index-1]["close"])
            today_open = float(selected[day_index]["open"])
            gap = (today_open/prev_close-1)*100 if prev_close else 0.0
            gaps.append(gap)
            max_gap = max(max_gap, abs(gap))
            if day_index % WINDOW_DAYS == 0:
                boundary_gaps.append({"date":selected[day_index]["date"],"overnightGapPct":gap})
    ret = (curve[-1]-1)*100
    sd = statistics.pstdev(daily) if len(daily)>1 else 0.0
    quality = bool(coverage >= 99 and max_close_jump <= 12 and max_gap <= 10)
    return {
        "tradingDays": len(selected), "coveragePct":coverage, "firstDate":selected[0]["date"], "lastDate":selected[-1]["date"],
        "firstOpen":float(selected[0]["open"]), "lastClose":float(selected[-1]["close"]),
        "returnPct": ret, "closeToCloseReturnPct":(float(selected[-1]["close"])/float(selected[0]["close"])-1)*100 if float(selected[0]["close"]) else None,
        "annualizedReturnPct": ((1+ret/100)**(252/len(dates))-1)*100 if ret>-100 else None,
        "maxDrawdownPct": max_dd*100,
        "sharpe252": avg(daily)/sd*math.sqrt(252) if sd>0 else None,
        "maxAbsDailyCloseChangePct":max_close_jump,"maxAbsOvernightGapPct":max_gap,
        "boundaryGaps":boundary_gaps,"dataQualityPass":quality
    }


def run_combined_portfolio(stocks, etfs, market_bars, broad_bars, broad_code, stock_cfg, etf_cfg):
    market = make_market_features(market_bars)
    broad = make_market_features(broad_bars)
    for day, m in market.items():
        b = broad.get(day)
        if b:
            m["broad_close"] = b["close"]
            m["broad_ma20"] = b["ma20"]
            m["broad_ma60"] = b["ma60"]
            m["broad_ma20_rising"] = b["ma20_rising"]
            m["broad_above20x2"] = b["above20x2"]
            m["broad_below20x2"] = b["below20x2"]
            m["broad_r20"] = b["r20"]
            m["broad_r60"] = b["r60"]
    stock_features, etf_features = make_features(stocks), make_features(etfs)
    calendar = [x["date"] for x in market_bars]
    n_windows = min(WINDOWS, len(calendar)//WINDOW_DAYS)
    start = len(calendar)-n_windows*WINDOW_DAYS
    folds = [calendar[start+i*WINDOW_DAYS:start+(i+1)*WINDOW_DAYS] for i in range(n_windows)]
    train_n = max(1, n_windows//2)
    val_n = max(1, (n_windows-train_n)//2)
    holdout_dates = [day for fold in folds[train_n+val_n:] for day in fold]

    def run_allocation(days, stock_weight, etf_weight, position_cap_pct=15):
        scfg, ecfg = dict(stock_cfg), dict(etf_cfg)
        # Two positions per sleeve; compare 15%/25% total-capital caps with uncapped sizing.
        stock_weight_in_sleeve = 0.50 if position_cap_pct is None else min(0.50, (position_cap_pct/100)/stock_weight)
        etf_weight_in_sleeve = 0.50 if position_cap_pct is None else min(0.50, (position_cap_pct/100)/etf_weight)
        scfg.update({"position_weight": stock_weight_in_sleeve, "max_positions": 2})
        ecfg.update({"position_weight": etf_weight_in_sleeve, "max_positions": 2})
        sr = simulate(days, stock_features, market, scfg, SELL_FEE_STOCK)
        er = simulate(days, etf_features, market, ecfg, SELL_FEE_ETF)
        if len(sr["equityCurve"]) != len(er["equityCurve"]):
            raise RuntimeError("个股/ETF组合回测日序列不一致")
        curve = [stock_weight*a + etf_weight*b for a,b in zip(sr["equityCurve"], er["equityCurve"])]
        daily, previous, peak, max_dd = [], 1.0, 1.0, 0.0
        for equity in curve:
            daily.append(equity/previous-1 if previous else 0.0)
            previous = equity
            peak = max(peak, equity)
            max_dd = max(max_dd, (peak-equity)/peak if peak else 0.0)
        trades = sr["trades"] + er["trades"]
        wins = ((sr["winRatePct"] or 0)*sr["trades"] + (er["winRatePct"] or 0)*er["trades"])/trades if trades else None
        return {
            "returnPct": (curve[-1]-1)*100 if curve else 0.0,
            "maxDrawdownPct": max_dd*100, "trades": trades, "winRatePct": wins,
            "equityCurve": curve, "dailyReturns": daily,
            "stockPositionWeightOfSleeve": scfg["position_weight"],
            "etfPositionWeightOfSleeve": ecfg["position_weight"]
        }

    allocation_results = []
    # Expand stock/ETF allocation and per-position-cap sensitivity.
    for stock_weight in (0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80):
      for position_cap_pct in (10, 15, 20, 25, 30, None):
        etf_weight = 1-stock_weight
        rows = [run_allocation(days, stock_weight, etf_weight, position_cap_pct) for days in folds]
        train = summarize(rows[:train_n])
        validation = summarize(rows[train_n:train_n+val_n])
        fold_holdout = summarize(rows[train_n+val_n:])
        continuous_run = run_allocation(holdout_dates, stock_weight, etf_weight, position_cap_pct)
        continuous = summarize_continuous(continuous_run, holdout_dates)
        train_obj = (train["meanReturnPct"] or -999) - 0.80*(train["meanMaxDrawdownPct"] or 0) - 0.15*(train["maxFoldDrawdownPct"] or 0) + 0.20*train["positiveFoldsPct"]
        val_obj = (validation["meanReturnPct"] or -999) - 0.80*(validation["meanMaxDrawdownPct"] or 0) - 0.15*(validation["maxFoldDrawdownPct"] or 0) + 0.20*validation["positiveFoldsPct"]
        qualification = bool(
            train["meanReturnPct"] > 0 and train["positiveFoldsPct"] >= 60
            and train["meanMaxDrawdownPct"] <= 18 and train["maxFoldDrawdownPct"] <= 25
            and validation["meanReturnPct"] > 0 and validation["positiveFoldsPct"] >= 50
            and validation["meanMaxDrawdownPct"] <= 15 and validation["maxFoldDrawdownPct"] <= 20
        )
        fold_pass = bool(
            fold_holdout["meanReturnPct"] > 0 and fold_holdout["positiveFoldsPct"] >= 75.0
            and fold_holdout["meanMaxDrawdownPct"] <= 10 and fold_holdout["maxFoldDrawdownPct"] <= 12
            and fold_holdout["trades"] >= 20
        )
        continuous_pass = bool(
            continuous["returnPct"] > 0 and (continuous["annualizedReturnPct"] or 0) >= 20
            and (continuous["sharpe252"] or 0) >= 1.5
            and continuous["maxDrawdownPct"] <= 10 and continuous["trades"] >= 20
        )
        allocation_results.append({
            "allocation": {"stockPct": stock_weight*100, "etfPct": etf_weight*100,
                           "maxPositionPctOfTotal": position_cap_pct, "maxTotalExposurePct": (60 if position_cap_pct is not None else 100),
                           "cashReservePctAtLeast": (40 if position_cap_pct is not None else 0)},
            "stockConfig": stock_cfg, "etfConfig": etf_cfg,
            "train": train, "validation": validation, "foldHoldout": fold_holdout,
            "continuousHoldout": continuous,
            "qualificationPass": qualification, "foldHoldoutPass": fold_pass,
            "continuousHoldoutPass": continuous_pass,
            "promoted": bool(qualification and fold_pass and continuous_pass),
            "objective": train_obj + 0.75*val_obj,
            "foldResults": [{"start": folds[i][0], "end": folds[i][-1],
                "role": "train" if i < train_n else ("validation" if i < train_n+val_n else "final_holdout"),
                **rows[i]} for i in range(n_windows)]
        })
    allocation_results.sort(key=lambda x:x["objective"], reverse=True)
    eligible = [x for x in allocation_results if x["qualificationPass"]]
    selected = eligible[0] if eligible else allocation_results[0]
    selected["allocationSensitivity"] = [{
        "allocation": x["allocation"], "qualificationPass": x["qualificationPass"],
        "foldHoldoutPass": x["foldHoldoutPass"], "continuousHoldoutPass": x["continuousHoldoutPass"],
        "promoted": x["promoted"], "train": x["train"], "validation": x["validation"],
        "foldHoldout": x["foldHoldout"], "continuousHoldout": x["continuousHoldout"]
    } for x in allocation_results]
    selected["benchmarks"] = {
        "588110": benchmark_continuous(market_bars, holdout_dates),
        broad_code: benchmark_continuous(broad_bars, holdout_dates)
    }
    selected["status"] = "ROBUST_HOLDOUT_PASS" if selected["promoted"] else "NO_ROBUST_HOLDOUT_PASS"
    selected["note"] = "股票与ETF仓位比例、单只仓位上限均仅由训练+验证期决定；比较15%、25%和不设单只上限（每个资产袖套最多2只、单只最多占该袖套50%），最终连续留出期不重置资金。取消15%单只上限不等于取消最多持仓数或现金约束。"
    return selected


def self_test():
    # Entry-day crash must not trigger a sale (T+1); the next day's gap must stop out.
    days = ["d1", "d2", "d3"]
    def feat(day, op, close, low, rsi=10, r5=-3):
        return {
            "bar": {"date": day, "open": op, "close": close, "low": low, "high": max(op, close)+1},
            "prev": {"date": "prior"}, "close": close, "prev_close": close,
            "ma5": close+1, "ma10": close, "ma20": 90, "ma60": 80,
            "ma20_prev5": 89, "ma60_prev10": 79, "r5": r5, "r20": 5, "r60": 10,
            "atr14": 1, "rsi2": rsi, "prev_high20": 100, "prev_low10": 95
        }
    features = {"X": {"d1": feat("d1",100,100,99), "d2": feat("d2",100,90,80), "d3": feat("d3",100,100,97,50,0)}}
    market = {d: {"below20x2": False} for d in days}
    # ATR stop must use the prior-close signal ATR, not fill-day ATR.
    features["X"]["d1"]["atr14"] = 1.0
    features["X"]["d2"]["atr14"] = 20.0
    cfg = {"family":"reversal","max_hold":5,"stop":"atr2.5","market":"none","regime_exit":False,"outlierUpper60Pct":80,"outlierLower60Pct":-40}
    result = simulate(days, features, market, cfg, SELL_FEE_STOCK)
    if result["trades"] != 1 or not (-1.0 < result["returnPct"] < -0.4):
        raise RuntimeError("T+1/ATR point-in-time stop self-test failed: " + json.dumps(result))
    print("Simulator self-test passed: T+1 entry-day protection, signal-date ATR and next-day gap stop.", flush=True)


def prepare_stock_research_universe(stock):
    """Select only fresh, point-in-time consistent stocks with full 252-session warmup."""
    raw_items = stock.get("items") or []
    latest_dates = [
        normalize_market_date((x.get("history") or [{}])[-1].get("date"))
        for x in raw_items if x.get("history")
    ]
    target_date = max(latest_dates) if latest_dates else None
    eligible, excluded = [], []
    for item in raw_items:
        code = str(item.get("code") or "UNKNOWN")
        bars = item.get("history") or []
        reasons = []
        dates = [normalize_market_date(x.get("date")) for x in bars]
        if len(bars) < 260:
            reasons.append("history_below_260_sessions")
        if item.get("adjustment") != "前复权":
            reasons.append("not_forward_adjusted")
        if item.get("dataStatus"):
            reasons.append("cached_or_degraded_data")
        if not dates or dates[-1] != target_date or (item.get("asOf") and normalize_market_date(item["asOf"]) != dates[-1]):
            reasons.append("not_current_common_session")
        if len(set(dates)) != len(dates) or dates != sorted(dates):
            reasons.append("duplicate_or_unsorted_dates")
        for bar in bars:
            try:
                op, high, low, close = (float(bar[k]) for k in ("open", "high", "low", "close"))
                if min(op, high, low, close) <= 0 or high < max(op, close, low) or low > min(op, close, high):
                    raise ValueError("invalid_ohlc")
            except Exception:
                reasons.append("invalid_ohlc")
                break
        if reasons:
            excluded.append({"code": code, "name": item.get("name"), "reasons": sorted(set(reasons)), "bars": len(bars), "latestDate": dates[-1] if dates else None})
        else:
            eligible.append(item)
    issues = []
    if len(eligible) < 50:
        issues.append("eligible stock universe below 50")
    if not target_date:
        issues.append("no valid stock history dates")
    audit = {
        "passed": not issues, "rawItemCount": len(raw_items), "eligibleItemCount": len(eligible),
        "excludedItemCount": len(excluded), "targetDate": target_date,
        "excluded": excluded, "issues": issues,
        "policy": "Only fresh forward-adjusted histories with >=260 sessions, valid OHLC, and a common latest session enter strategy-family research. Excluded items remain visible and are not silently backfilled."
    }
    return eligible, audit


def audit_etf_research_input(etfs):
    issues = []
    short = [str(x.get("code")) for x in etfs if len(x.get("history") or []) < 180]
    bad = [str(x.get("code")) for x in etfs if x.get("adjustment") != "前复权"]
    if len(etfs) < 25:
        issues.append("ETF universe below 25")
    if short:
        issues.append("ETF histories shorter than 180 bars: " + ",".join(short))
    if bad:
        issues.append("ETF histories are not forward-adjusted: " + ",".join(bad))
    return {"passed": not issues, "itemCount": len(etfs), "issues": issues}


def main():
    self_test()
    stock = json.loads(Path("stock-pool-data.json").read_text(encoding="utf-8"))
    etf = json.loads(Path("recommendations.json").read_text(encoding="utf-8"))
    market = stock.get("marketVane") or []
    stocks, stock_audit = prepare_stock_research_universe(stock)
    etfs = [x for x in (etf.get("items") or []) if x.get("adjustment") == "前复权" and len(x.get("history") or []) >= 260]
    etf_audit = audit_etf_research_input(etfs)
    if not stock_audit["passed"] or not etf_audit["passed"] or len(market) < 700:
        raise RuntimeError("研究输入数据质量门禁未通过，禁止生成策略报告：" + json.dumps({
            "stockAudit": stock_audit, "etfAudit": etf_audit, "marketBars": len(market)
        }, ensure_ascii=False))
    broad_code, broad_market, broad_source = fetch_broad_market_index([x.get("date") for x in market])
    expected_dates = {normalize_market_date(x.get("date")) for x in market}
    broad_dates = {normalize_market_date(x.get("date")) for x in broad_market}
    broad_overlap = sorted(expected_dates & broad_dates)
    broad_diagnostics = {
        "broadBars": len(broad_market), "marketBars": len(market),
        "broadDateRange": [min(broad_dates), max(broad_dates)] if broad_dates else None,
        "marketDateRange": [min(expected_dates), max(expected_dates)] if expected_dates else None,
        "overlapBars": len(broad_overlap),
        "overlapPct": len(broad_overlap)/len(expected_dates)*100 if expected_dates else 0,
        "broadSample": sorted(broad_dates)[:3] + sorted(broad_dates)[-3:],
        "marketSample": sorted(expected_dates)[:3] + sorted(expected_dates)[-3:]
    }
    print("Fetched broad market index", broad_code, "source", broad_source, "diagnostics", json.dumps(broad_diagnostics, ensure_ascii=False), flush=True)
    report = {
        "version": "2026.12.29.family-research.27",
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "dataAsOf": stock.get("asOf"),
        "inputQualityAudit": {"stock": stock_audit, "etf": etf_audit},
        "broadMarketIndex": broad_code,
        "broadMarketSource": broad_source,
        "broadMarketDiagnostics": broad_diagnostics,
        "stock": optimize("个股", stocks, market, broad_market, broad_code, False),
        "etf": optimize("ETF", etfs, market, broad_market, broad_code, True),
        "researchNote": "第27轮：在19类策略家族研究基础上，新增风险预算0.6%且不设单只15%仓位上限的对照模式；个股/ETF比较等权25%、固定15%上限、风险预算+15%上限、风险预算无15%上限。组合层面扩展为个股20%-80%仓位、单只总资金上限10/15/20/25/30%及不设固定上限；正式晋级要求连续留出年化>=20%、夏普>=1.5、最大回撤<=10%，滚动留出正收益窗口>=75%；训练+验证选参，最终连续留出封存检验。取消单只上限不取消最多4只个股/ETF持仓数量、风险预算和现金余额约束。 "
    }
    report["combinedPortfolio"] = run_combined_portfolio(
        stocks, etfs, market, broad_market, broad_code,
        (report["stock"]["selectedByTrainValidation"] or report["stock"]["positionSizingSensitivity"]["bestByMode"]["cap15"])["config"],
        (report["etf"]["selectedByTrainValidation"] or report["etf"]["positionSizingSensitivity"]["bestByMode"]["cap15"])["config"]
    )
    Path("strategy-family-research.json").write_text(json.dumps(report, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({
        "version": report["version"], "stockStatus": report["stock"]["status"],
        "etfStatus": report["etf"]["status"],
        "stockPrequalified": report["stock"]["prequalifiedCount"],
        "etfPrequalified": report["etf"]["prequalifiedCount"],
        "stockSelected": report["stock"]["selectedByTrainValidation"]["config"] if report["stock"]["selectedByTrainValidation"] else None,
        "etfSelected": report["etf"]["selectedByTrainValidation"]["config"] if report["etf"]["selectedByTrainValidation"] else None
    }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
