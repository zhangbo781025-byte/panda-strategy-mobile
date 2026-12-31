#!/usr/bin/env python3
# Manual refresh trigger: 2026-12-31 dashboard TOP4 release
"""Fetch and calculate the 44-ETF daily ranking on GitHub Actions runners.

Eastmoney is the preferred adjusted daily-bar source. Sina/Tencent are fallbacks;
unadjusted fallback data is clearly marked and cannot emit formal MA10 trade signals.
"""
import concurrent.futures
import datetime as dt
import json
import math
import statistics
import sys
import time
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ETF_POOL = [
  {
    'code': '159865',
    'name': '养殖ETF国泰',
    'type': '农业养殖'
  },
  {
    'code': '159992',
    'name': '创新药ETF银华',
    'type': '医药健康'
  },
  {
    'code': '512170',
    'name': '医疗ETF华宝',
    'type': '医药健康'
  },
  {
    'code': '159985',
    'name': '豆粕ETF华夏',
    'type': '农产品'
  },
  {
    'code': '512480',
    'name': '半导体ETF国联安',
    'type': '半导体芯片'
  },
  {
    'code': '159825',
    'name': '农业ETF富国',
    'type': '农业养殖'
  },
  {
    'code': '159732',
    'name': '消费电子ETF华夏',
    'type': '消费科技'
  },
  {
    'code': '515230',
    'name': '软件ETF国泰',
    'type': '软件科技'
  },
  {
    'code': '159995',
    'name': '芯片ETF华夏',
    'type': '半导体芯片'
  },
  {
    'code': '159851',
    'name': '金融科技ETF华宝',
    'type': '金融科技'
  },
  {
    'code': '516110',
    'name': '汽车ETF国泰',
    'type': '汽车产业'
  },
  {
    'code': '588200',
    'name': '科创芯片ETF嘉实',
    'type': '半导体芯片'
  },
  {
    'code': '159363',
    'name': '创业板人工智能ETF',
    'type': '人工智能'
  },
  {
    'code': '512070',
    'name': '证券保险ETF易方达',
    'type': '金融证券'
  },
  {
    'code': '159755',
    'name': '电池ETF广发',
    'type': '新能源'
  },
  {
    'code': '560080',
    'name': '中药ETF汇添富',
    'type': '医药健康'
  },
  {
    'code': '518880',
    'name': '黄金ETF华安',
    'type': '黄金商品'
  },
  {
    'code': '588110',
    'name': '科创成长ETF广发',
    'type': '科创成长'
  },
  {
    'code': '512200',
    'name': '房地产ETF南方',
    'type': '房地产'
  },
  {
    'code': '159766',
    'name': '旅游ETF富国',
    'type': '旅游消费'
  },
  {
    'code': '512690',
    'name': '酒ETF鹏华',
    'type': '消费食品'
  },
  {
    'code': '159218',
    'name': '卫星ETF招商',
    'type': '卫星航天'
  },
  {
    'code': '159928',
    'name': '消费ETF汇添富',
    'type': '消费食品'
  },
  {
    'code': '159263',
    'name': '价值ETF易方达',
    'type': '价值风格'
  },
  {
    'code': '515220',
    'name': '煤炭ETF国泰',
    'type': '周期资源'
  },
  {
    'code': '515790',
    'name': '光伏ETF华泰柏瑞',
    'type': '新能源'
  },
  {
    'code': '515080',
    'name': '中证红利ETF招商',
    'type': '红利低波'
  },
  {
    'code': '515180',
    'name': '红利ETF易方达',
    'type': '红利低波'
  },
  {
    'code': '510030',
    'name': '价值ETF华宝',
    'type': '价值风格'
  },
  {
    'code': '512800',
    'name': '银行ETF华宝',
    'type': '金融证券'
  },
  {
    'code': '512880',
    'name': '证券ETF国泰',
    'type': '金融证券'
  },
  {
    'code': '510230',
    'name': '金融ETF国泰',
    'type': '金融证券'
  },
  {
    'code': '516020',
    'name': '化工ETF华宝',
    'type': '周期化工'
  },
  {
    'code': '515880',
    'name': '通信ETF国泰',
    'type': '通信科技'
  },
  {
    'code': '159259',
    'name': '成长ETF易方达',
    'type': '成长风格'
  },
  {
    'code': '512710',
    'name': '军工龙头ETF富国',
    'type': '军工航天'
  },
  {
    'code': '515210',
    'name': '钢铁ETF国泰',
    'type': '周期资源'
  },
  {
    'code': '159967',
    'name': '创业板成长ETF',
    'type': '成长风格'
  },
  {
    'code': '159046',
    'name': '绿电ETF天弘',
    'type': '绿色电力'
  },
  {
    'code': '562550',
    'name': '绿电ETF华夏',
    'type': '绿色电力'
  },
  {
    'code': '159611',
    'name': '电力ETF广发',
    'type': '绿色电力'
  },
  {
    'code': '516970',
    'name': '基建ETF广发',
    'type': '基建工程'
  },
  {
    'code': '159638',
    'name': '航空航天ETF嘉实',
    'type': '军工航天'
  },
  {
    'code': '516160',
    'name': '新能源ETF南方',
    'type': '新能源'
  }
]
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json,text/plain,*/*", "Referer": "https://quote.eastmoney.com/"}
BAOSTOCK_LOCK = threading.Lock()
FIELDS1 = "f1,f2,f3,f4,f5,f6"
FIELDS2 = "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"


def get_json(url, headers=None, timeout=18):
    req = urllib.request.Request(url, headers={**HEADERS, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read().decode("utf-8", "replace")
        return json.loads(raw)


def eastmoney_bars(code):
    market = "1" if code.startswith(("5", "6", "9")) else "0"
    params = {
        "secid": f"{market}.{code}", "fields1": FIELDS1, "fields2": FIELDS2,
        "klt": "101", "fqt": "1", "beg": "19900101", "end": "20500101", "lmt": "100000",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
    }
    errors = []
    for host in ("https://push2his.eastmoney.com", "https://push2delay.eastmoney.com", "https://push2.eastmoney.com"):
        try:
            url = host + "/api/qt/stock/kline/get?" + urllib.parse.urlencode(params)
            data = get_json(url).get("data") or {}
            rows = data.get("klines") or []
            bars = []
            for row in rows:
                a = row.split(",")
                if len(a) < 7:
                    continue
                bar = {"date": a[0], "open": float(a[1]), "close": float(a[2]),
                       "high": float(a[3]), "low": float(a[4]), "volume": float(a[5]),
                       "amount": float(a[6]), "turnover": float(a[10]) if len(a) > 10 else None,
                       "source": "东方财富日K", "adjustment": "前复权"}
                if bar["close"] > 0 and bar["high"] > 0 and bar["low"] > 0:
                    bars.append(bar)
            if len(bars) >= 61:
                return bars
            errors.append(f"{host}:有效日K={len(bars)}")
        except Exception as exc:
            errors.append(f"{host}:{exc}")
    raise RuntimeError("东方财富不可用；".join(errors))


def sina_bars(code):
    market = "sh" if code.startswith(("5", "6", "9")) else "sz"
    symbol = market + code
    bases = (
        "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData",
        "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData",
    )
    errors = []
    for base in bases:
        try:
            params = urllib.parse.urlencode({"symbol": symbol, "scale": "760", "ma": "no", "datalen": "760"})
            rows = get_json(base + "?" + params, {"Referer": "https://finance.sina.com.cn/"})
            bars = []
            if isinstance(rows, list):
                for row in rows:
                    close = float(row.get("close") or 0)
                    volume = float(row.get("volume") or 0)
                    day = str(row.get("day") or "")[:10]
                    if day and close > 0:
                        bars.append({"date": day, "open": float(row.get("open") or close),
                                     "close": close, "high": float(row.get("high") or close),
                                     "low": float(row.get("low") or close), "volume": volume,
                                     "amount": float(row.get("amount") or volume * close),
                                     "turnover": None, "source": "新浪财经日K", "adjustment": "未复权"})
            if len(bars) >= 61:
                return bars[-760:]
            errors.append(f"{base}:有效日K={len(bars)}")
        except Exception as exc:
            errors.append(f"{base}:{exc}")
    raise RuntimeError("新浪不可用；".join(errors))


def tencent_bars(code):
    market = "sh" if code.startswith(("5", "6", "9")) else "sz"
    param = ",".join((market + code, "day", "", "", "760", "qfq"))
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?" + urllib.parse.urlencode({"param": param})
    data = get_json(url, {"Referer": "https://gu.qq.com/"})
    node = ((data.get("data") or {}).get(market + code) or {})
    rows = node.get("qfqday") or node.get("day") or []
    bars = []
    for row in rows:
        if len(row) < 6:
            continue
        close = float(row[2] or 0)
        volume = float(row[5] or 0)
        if close > 0:
            bars.append({"date": str(row[0])[:10], "open": float(row[1] or close),
                         "close": close, "high": float(row[3] or close), "low": float(row[4] or close),
                         "volume": volume, "amount": float(row[6]) if len(row) > 6 else volume * close * 100,
                         "turnover": None, "source": "腾讯财经日K",
                         "adjustment": "前复权" if node.get("qfqday") else "未复权"})
    if len(bars) < 61:
        raise RuntimeError(f"腾讯有效日K不足61根：{len(bars)}")
    return bars[-760:]


def baostock_bars(code):
    """Full forward-adjusted ETF history; caller owns one persistent session."""
    import baostock as bs
    market = "sh" if code.startswith(("5", "6", "9")) else "sz"
    bs_code = market + "." + code
    with BAOSTOCK_LOCK:
        rs = bs.query_history_k_data_plus(
            bs_code,
            "date,code,open,high,low,close,volume,amount,adjustflag,turn",
            start_date="1990-01-01",
            end_date=dt.date.today().isoformat(),
            frequency="d",
            adjustflag="2",
        )
        if rs.error_code != "0":
            raise RuntimeError("Baostock query failed: " + rs.error_msg)
        bars = []
        while rs.next():
            row = dict(zip(rs.fields, rs.get_row_data()))
            close = float(row.get("close") or 0)
            if close <= 0:
                continue
            bars.append({
                "date": row["date"], "open": float(row.get("open") or close),
                "close": close, "high": float(row.get("high") or close),
                "low": float(row.get("low") or close), "volume": float(row.get("volume") or 0),
                "amount": float(row.get("amount") or 0),
                "turnover": float(row["turn"]) if row.get("turn") not in (None, "") else None,
                "source": "Baostock ETF日K", "adjustment": "前复权",
            })
        bars.sort(key=lambda x:x["date"])
        if len(bars) < 61:
            raise RuntimeError(f"Baostock前复权有效日K不足61根：{len(bars)}")
        if len({x["date"] for x in bars}) != len(bars):
            raise RuntimeError("ETF日线日期重复")
        return bars


def fetch_bars(item):
    code = item["code"]
    # Baostock supplies the complete adjusted price series. Eastmoney is used
    # only to fill missing volume/amount/turnover fields by exact trading date;
    # prices are never mixed across providers.
    bars = baostock_bars(code)
    try:
        supplement = eastmoney_bars(code)
        by_date = {x["date"]: x for x in supplement}
        for bar in bars:
            other = by_date.get(bar["date"])
            if not other:
                continue
            if not bar.get("turnover") and other.get("turnover") is not None:
                bar["turnover"] = other["turnover"]
                bar["turnoverSource"] = "东方财富补齐"
            if float(bar.get("volume") or 0) <= 0 and float(other.get("volume") or 0) > 0:
                # Eastmoney daily volume is lots; Baostock volume is shares.
                bar["volume"] = float(other["volume"]) * 100
                bar["volumeSource"] = "东方财富补齐"
            if float(bar.get("amount") or 0) <= 0 and float(other.get("amount") or 0) > 0:
                bar["amount"] = float(other["amount"])
                bar["amountSource"] = "东方财富补齐"
    except Exception as exc:
        print("[WARN]", code, "Eastmoney field supplement unavailable:", str(exc), file=sys.stderr, flush=True)
    # No-trade/suspended rows are not executable K-lines. Exclude them instead
    # of retaining zero-volume records that distort liquidity and volume ratios.
    bars = [x for x in bars if float(x.get("volume") or 0) > 0 and float(x.get("amount") or 0) > 0]
    bars.sort(key=lambda x: x["date"])
    if len(bars) < 61:
        raise RuntimeError("剔除无成交记录后有效前复权日K不足61根")
    if len({x["date"] for x in bars}) != len(bars):
        raise RuntimeError("ETF日线日期重复")
    return item, bars

def mean(values):
    return sum(values) / len(values) if values else 0.0



def calculate(item, bars):
    if len(bars) < 61:
        raise RuntimeError(f"有效日线不足61根：{len(bars)}")
    closes = [x["close"] for x in bars]
    last, prev = closes[-1], closes[-2]
    ma10, prev_ma10 = mean(closes[-10:]), mean(closes[-11:-1])
    ma20, ma60 = mean(closes[-20:]), mean(closes[-60:])
    r5 = (last / closes[-6] - 1) * 100
    r20 = (last / closes[-21] - 1) * 100
    r60 = (last / closes[-61] - 1) * 100
    amount20 = mean([x["amount"] for x in bars[-20:]]) / 1e8
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
    vol = math.sqrt(sum(x * x for x in rets) / max(1, len(rets))) * math.sqrt(250) * 100
    trend = int(last > ma10) + int(last > ma20) + int(ma20 > ma60)
    momentum = max(0, min(100, 50 + r5 * 4 + r20 * 1.6 + r60 * 0.55))
    liquidity = max(0, min(100, amount20 / 10 * 100))
    vol_quality = max(0, min(100, 100 - vol * 2))
    score = round(max(0, min(100, momentum * 0.45 + trend / 3 * 30 + liquidity * 0.15 + vol_quality * 0.10)))
    prev_above, now_above = prev > prev_ma10, last > ma10
    adjusted = bars[-1].get("adjustment") == "前复权"
    buy = adjusted and prev_above and now_above and last > ma20 and score >= 55
    sell = adjusted and prev < prev_ma10 and last < ma10
    if not adjusted:
        signal = "备用未复权·观察"
        reason = "备用数据未复权，为避免除权影响误报，暂不发出正式买卖信号"
    elif buy:
        signal, reason = "买入信号", "连续两日站上各自MA10，且收盘高于MA20、评分达标"
    elif sell:
        signal, reason = "卖出信号", "连续两日收盘跌破各自MA10，触发退出复核"
    else:
        signal = "站上MA10·观察" if last > ma10 else ("跌破MA10·观察" if last < ma10 else "MA10附近·观察")
        reason = "尚未满足连续两日买卖确认"
    return {**item, "asOf": bars[-1]["date"], "close": last,
            "changePct": (last / prev - 1) * 100, "ma10": ma10, "prevMa10": prev_ma10,
            "prevClose": prev, "ma20": ma20, "ma60": ma60, "r5": r5, "r20": r20, "r60": r60,
            "amount20": amount20, "volatility": vol, "score": score, "trend": trend,
            "signal": signal, "signalReason": reason, "buySignal": buy, "sellSignal": sell,
            "bars": len(bars), "historyStart": bars[0]["date"], "historyBars": len(bars),
            "historyCoverage": "Baostock ETF全历史" if bars[-1].get("source") == "Baostock ETF日K" else "备用源历史窗口",
            "dataSource": bars[-1].get("source", "未知"), "adjustment": bars[-1].get("adjustment", "未知"), "history": bars}


def apply_active_strategy(results):
    market = next((x for x in results if str(x.get("code")) == "588110"), None)
    market_gate = False
    if market and market.get("adjustment") == "前复权":
        c = [float(x["close"]) for x in market.get("history", [])]
        if len(c) >= 21:
            ma10 = mean(c[-10:])
            prev_ma10 = mean(c[-11:-1])
            ma20 = mean(c[-20:])
            market_gate = c[-1] > ma10 and c[-2] > prev_ma10 and c[-1] > ma20
    for item in results:
        bars = item.get("history") or []
        c = [float(x["close"]) for x in bars]
        v = [float(x.get("volume") or 0) for x in bars]
        a = [float(x.get("amount") or 0) for x in bars]
        if len(c) < 61:
            item.update({"strategyEligible": False, "buySignal": False, "sellSignal": False,
                         "signalReason": "有效历史不足61根"})
            continue
        ma10, prev_ma10, ma20 = mean(c[-10:]), mean(c[-11:-1]), mean(c[-20:])
        amount20 = mean(a[-21:-1])
        amount_ratio = a[-1] / amount20 if amount20 > 0 else None
        volume20 = mean(v[-21:-1])
        volume_ratio = v[-1] / volume20 if volume20 > 0 else None
        returns = [c[i] / c[i-1] - 1 for i in range(len(c)-20, len(c)) if c[i-1] > 0]
        volatility = statistics.pstdev(returns) * math.sqrt(250) * 100 if len(returns) == 20 else None
        bar = bars[-1]
        high, low = float(bar.get("high") or c[-1]), float(bar.get("low") or c[-1])
        clv = (c[-1] - low) / (high - low) if high > low else .5
        r10 = (c[-1] / c[-11] - 1) * 100
        score = .10 * item["r5"] + .25 * r10 + .65 * item["r20"]
        adjusted = item.get("adjustment") == "前复权"
        filters = {
            "amount20": amount20 >= 25_000_000,
            "amountRatio": amount_ratio is not None and amount_ratio >= .9,
            "volatility": volatility is not None and volatility <= 43,
            "aboveMA20": c[-1] > ma20,
            "volumeRatio": volume_ratio is not None and volume_ratio >= 1.1,
            "clv": clv >= .55
        }
        eligible = adjusted and all(filters.values())
        above_two = c[-2] > prev_ma10 and c[-1] > ma10
        below_two = c[-2] < prev_ma10 and c[-1] < ma10
        buy = eligible and above_two and market_gate
        sell = False
        reasons = [key for key, ok in filters.items() if not ok]
        if not above_two: reasons.append("MA10双日未确认")
        if not market_gate: reasons.append("588110市场准入未通过")
        item.update({
            "r10": r10, "score": score, "strategyScore": score,
            "amount20": amount20 / 1e8, "amount20Cny": amount20,
            "amountRatio": amount_ratio, "volumeRatio": volume_ratio,
            "volatility": volatility, "clv": clv,
            "strategyEligible": eligible, "marketGate": market_gate,
            "buySignal": buy, "sellSignal": sell, "trendExitCondition": adjusted and below_two,
            "signal": "买入信号" if buy else ("卖出信号" if sell else ("筛选通过·等待确认" if eligible else "策略筛选未通过")),
            "signalReason": "MA10双日确认、MA20、量价筛选及588110准入通过" if buy else ("连续两日收盘低于MA10，次日开盘退出" if sell else "；".join(reasons)),
            "stopLossPct": 2.3
        })
    return market_gate


def main():
    results, failures = [], []
    import baostock as bs
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError("Baostock login failed: " + login.error_msg)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(fetch_bars, item): item for item in ETF_POOL}
            for future in concurrent.futures.as_completed(futures):
                item = futures[future]
                try:
                    fetched_item, bars = future.result()
                    results.append(calculate(fetched_item, bars))
                except Exception as exc:
                    failures.append({**item, "error": str(exc)})
                    print(f"[ETF-ERROR] {item['code']}: {exc}", file=sys.stderr)
    finally:
        bs.logout()
    if failures or len(results) != 44:
        print(f"ETF日线覆盖不完整：{len(results)}/44；失败{len(failures)}只", file=sys.stderr)
        for failure in failures:
            print(f"{failure['code']} {failure['name']}: {failure['error']}", file=sys.stderr)
        return 1
    market_gate = apply_active_strategy(results)
    results.sort(key=lambda x: (bool(x.get("strategyEligible")), float(x.get("score") or -999)), reverse=True)
    dates = sorted(x["asOf"] for x in results)
    source_counts = {}
    for item in results:
        source_counts[item["dataSource"]] = source_counts.get(item["dataSource"], 0) + 1
    payload = {
        "ok": True, "asOf": dates[0], "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "basis": "GitHub Actions直连行情源；优先东方财富前复权日线，备用源明确标记",
        "activeStrategyVersion": "2026.12.31.6",
        "marketGate": market_gate,
        "method": "ETF独立策略：MA10双日站上+MA20；588110连续两日站上MA10且高于MA20；20日均额≥2500万元、成交额比≥0.9、年化波动≤43%、量比≥1.1、CLV≥0.55；评分=5/10/20日收益10/25/65；固定止损2.3%。仅刷新行情和信号，不运行历史回测",
        "items": results, "unavailable": [], "sourceSummary": source_counts,
        "coverage": {"valid": len(results), "total": 44}
    }
    Path("recommendations.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({"coverage": payload["coverage"], "asOf": payload["asOf"], "sources": source_counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
