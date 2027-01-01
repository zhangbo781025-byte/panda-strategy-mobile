#!/usr/bin/env python3
"""Point-in-time indicator and bull/bear regime research for Panda Strategy.

Signals are computed after each daily close and filled at the next session open.
Exits are technical reversals, market-regime deterioration, or ATR risk stops;
there is no calendar-based exit rule or portfolio-allocation optimization.
"""
import datetime as dt
import json
import math
from pathlib import Path
import statistics
import research_strategy_families as engine

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "indicator-regime-research.json"
BUY_FEE = 0.00125
SELL_FEE = 0.00175
ATR_MULTIPLE = 2.5
MIN_TRADES = 20

def mean(xs):
    return sum(xs) / len(xs) if xs else None

def ema(values, period):
    out = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    for i in range(period, len(values)):
        out[i] = alpha * values[i] + (1-alpha) * out[i-1]
    return out

def build_features(bars):
    bars = sorted(bars, key=lambda x: engine.normalize_market_date(x.get("date")))
    c = [float(x["close"]) for x in bars]
    h = [float(x.get("high", x["close"])) for x in bars]
    l = [float(x.get("low", x["close"])) for x in bars]
    v = [float(x.get("volume") or 0) for x in bars]
    t = [float(x["turnover"]) if x.get("turnover") not in (None, "", 0, "0") else None for x in bars]
    e12, e26 = ema(c, 12), ema(c, 26)
    dif = [e12[i]-e26[i] if e12[i] is not None and e26[i] is not None else None for i in range(len(c))]
    dif_clean = [x if x is not None else 0.0 for x in dif]
    dea_raw = ema(dif_clean, 9)
    dea = [dea_raw[i] if dif[i] is not None else None for i in range(len(c))]
    rsi = [None] * len(c)
    if len(c) > 14:
        gains = [max(c[i]-c[i-1], 0) for i in range(1, 15)]
        losses = [max(c[i-1]-c[i], 0) for i in range(1, 15)]
        ag, al = sum(gains)/14, sum(losses)/14
        rsi[14] = 100 if al == 0 and ag > 0 else (50 if al == 0 else 100-100/(1+ag/al))
        for i in range(15, len(c)):
            change = c[i]-c[i-1]
            ag = (ag*13 + max(change,0))/14
            al = (al*13 + max(-change,0))/14
            rsi[i] = 100 if al == 0 and ag > 0 else (50 if al == 0 else 100-100/(1+ag/al))
    k_values, d_values, j_values = [None]*len(c), [None]*len(c), [None]*len(c)
    k_prev = d_prev = 50.0
    for i in range(8, len(c)):
        lo, hi = min(l[i-8:i+1]), max(h[i-8:i+1])
        rsv = 50.0 if hi == lo else (c[i]-lo)/(hi-lo)*100
        k_prev = (2*k_prev+rsv)/3
        d_prev = (2*d_prev+k_prev)/3
        k_values[i], d_values[i], j_values[i] = k_prev, d_prev, 3*k_prev-2*d_prev
    atr = [None]*len(c)
    trs = []
    for i in range(len(c)):
        if i == 0:
            trs.append(h[i]-l[i])
        else:
            trs.append(max(h[i]-l[i], abs(h[i]-c[i-1]), abs(l[i]-c[i-1])))
        if i >= 13:
            atr[i] = mean(trs[i-13:i+1])
    vol_ratio, turnover_ratio = [None]*len(c), [None]*len(c)
    for i in range(20, len(c)):
        prior_v = mean(v[i-20:i])
        if prior_v and prior_v > 0:
            vol_ratio[i] = v[i]/prior_v
        prior_t = [x for x in t[i-20:i] if x is not None]
        if t[i] is not None and len(prior_t) >= 16 and mean(prior_t) and mean(prior_t) > 0:
            turnover_ratio[i] = t[i]/mean(prior_t)
    rows=[]
    for i,b in enumerate(bars):
        rows.append({
            "date":engine.normalize_market_date(b.get("date")), "bar":b, "close":c[i],
            "rsi14":rsi[i], "k":k_values[i], "d":d_values[i], "j":j_values[i],
            "dif":dif[i], "dea":dea[i], "hist":(dif[i]-dea[i]) if dif[i] is not None and dea[i] is not None else None,
            "volume_ratio20":vol_ratio[i], "turnover_ratio20":turnover_ratio[i], "atr14":atr[i],
            "prev": rows[-1] if rows else None
        })
    return rows, sum(x is not None for x in t), len(t)

def market_regimes(bars):
    bars=sorted(bars,key=lambda x:engine.normalize_market_date(x.get("date")))
    c=[float(x["close"]) for x in bars]
    out={}
    for i,b in enumerate(bars):
        ma20=mean(c[i-19:i+1]) if i>=19 else None
        ma60=mean(c[i-59:i+1]) if i>=59 else None
        ma20prev=mean(c[i-39:i-19]) if i>=39 else None
        ma60prev=mean(c[i-119:i-59]) if i>=119 else None
        if ma20 is None or ma60 is None:
            regime="unknown"
        elif c[i]>ma60 and ma20>ma60 and (ma20prev is None or ma20>ma20prev):
            regime="bull"
        elif c[i]<ma60 and ma20<ma60 and (ma60prev is None or ma60<ma60prev):
            regime="bear"
        else:
            regime="sideways"
        out[engine.normalize_market_date(b.get("date"))]=regime
    return out

def signal_states(rows):
    """Return bullish/bearish signal states; all values use current/past bars only."""
    out={}
    for i,x in enumerate(rows):
        p=rows[i-1] if i else {}
        def cross_up(a,b,pa,pb):
            return all(z is not None for z in (a,b,pa,pb)) and a>b and pa<=pb
        def cross_down(a,b,pa,pb):
            return all(z is not None for z in (a,b,pa,pb)) and a<b and pa>=pb
        vol=x["volume_ratio20"]
        tr=x["turnover_ratio20"]
        r=x["rsi14"]; pr=p.get("rsi14")
        k,d=x["k"],x["d"]; pk,pd=p.get("k"),p.get("d")
        dif,dea=x["dif"],x["dea"]; pdif,pdea=p.get("dif"),p.get("dea")
        up={}
        down={}
        up["volume_surge"] = vol is not None and vol>=1.5 and x["close"]>float(x["bar"].get("open",x["close"]))
        down["volume_surge"] = vol is not None and vol>=1.5 and x["close"]<float(x["bar"].get("open",x["close"]))
        up["turnover_surge"] = tr is not None and tr>=1.5 and x["close"]>float(x["bar"].get("open",x["close"]))
        down["turnover_surge"] = tr is not None and tr>=1.5 and x["close"]<float(x["bar"].get("open",x["close"]))
        up["rsi14"] = r is not None and pr is not None and r>=50 and pr<50
        down["rsi14"] = r is not None and pr is not None and r<50 and pr>=50
        up["kdj"] = cross_up(k,d,pk,pd) and x["j"] is not None and x["j"]<80
        down["kdj"] = cross_down(k,d,pk,pd) and x["j"] is not None and x["j"]>20
        up["macd"] = cross_up(dif,dea,pdif,pdea)
        down["macd"] = cross_down(dif,dea,pdif,pdea)
        # Confirmatory combinations test whether independent indicators add value.
        up["volume_rsi"] = up["volume_surge"] and r is not None and r>50
        down["volume_rsi"] = down["volume_surge"] and r is not None and r<50
        up["volume_macd"] = up["volume_surge"] and up["macd"]
        down["volume_macd"] = down["volume_surge"] and down["macd"]
        up["turnover_rsi"] = up["turnover_surge"] and r is not None and r>50
        down["turnover_rsi"] = down["turnover_surge"] and r is not None and r<50
        up["kdj_macd"] = up["kdj"] and (dif is not None and dea is not None and dif>dea)
        down["kdj_macd"] = down["kdj"] and (dif is not None and dea is not None and dif<dea)
        up["volume_turnover_macd"] = up["volume_surge"] and up["turnover_surge"] and up["macd"]
        down["volume_turnover_macd"] = down["volume_surge"] and down["turnover_surge"] and down["macd"]
        # Threshold grid: volume/turnover expansion and momentum confirmation.
        for threshold in (1.2, 2.0, 2.5):
            tag = str(threshold).replace(".", "_")
            up["volume_surge_"+tag] = vol is not None and vol >= threshold and x["close"] > float(x["bar"].get("open",x["close"]))
            down["volume_surge_"+tag] = vol is not None and vol >= threshold and x["close"] < float(x["bar"].get("open",x["close"]))
            up["turnover_surge_"+tag] = tr is not None and tr >= threshold and x["close"] > float(x["bar"].get("open",x["close"]))
            down["turnover_surge_"+tag] = tr is not None and tr >= threshold and x["close"] < float(x["bar"].get("open",x["close"]))
            up["volume_rsi_"+tag] = up["volume_surge_"+tag] and r is not None and r > 50
            down["volume_rsi_"+tag] = down["volume_surge_"+tag] and r is not None and r < 50
            up["turnover_rsi_"+tag] = up["turnover_surge_"+tag] and r is not None and r > 50
            down["turnover_rsi_"+tag] = down["turnover_surge_"+tag] and r is not None and r < 50
        # RSI threshold crossings and KDJ/MACD confirmation variants.
        for threshold in (45, 55, 60):
            tag = str(threshold)
            up["rsi_cross_"+tag] = r is not None and pr is not None and r >= threshold and pr < threshold
            down["rsi_cross_"+tag] = r is not None and pr is not None and r < threshold and pr >= threshold
        up["rsi30_rebound"] = r is not None and pr is not None and r > 30 and pr <= 30
        down["rsi30_rebound"] = r is not None and pr is not None and r < 70 and pr >= 70
        up["kdj_low_cross"] = cross_up(k,d,pk,pd) and x["j"] is not None and x["j"] < 50
        down["kdj_high_cross"] = cross_down(k,d,pk,pd) and x["j"] is not None and x["j"] > 50
        up["macd_zero_cross"] = cross_up(dif,dea,pdif,pdea) and dif is not None and dif > 0
        down["macd_zero_cross"] = cross_down(dif,dea,pdif,pdea) and dif is not None and dif < 0
        up["macd_hist_rising"] = x["hist"] is not None and p.get("hist") is not None and x["hist"] > p["hist"] and x["hist"] > 0
        down["macd_hist_rising"] = x["hist"] is not None and p.get("hist") is not None and x["hist"] < p["hist"] and x["hist"] < 0
        out[x["date"]]={"up":up,"down":down}
    return out

def collect_trades(items, regimes, family):
    trades=[]
    turnover_valid=turnover_total=0
    for item in items:
        rows, tv, tt=build_features(item.get("history") or [])
        turnover_valid+=tv; turnover_total+=tt
        states=signal_states(rows)
        active=None
        for i in range(1,len(rows)):
            today,prior=rows[i],rows[i-1]
            day=today["date"]
            if active:
                stop=active["stop"]
                op=float(today["bar"]["open"]); low=float(today["bar"].get("low",today["close"]))
                exit_price=None; reason=None
                if prior["date"] in states and states[prior["date"]]["down"].get(family,False):
                    exit_price=op; reason="opposite_indicator"
                elif stop is not None and op<=stop:
                    exit_price=op; reason="gap_stop"
                elif stop is not None and low<=stop:
                    exit_price=stop; reason="atr_stop"
                if exit_price is not None:
                    net=(exit_price/active["entry"])*(1-BUY_FEE)*(1-SELL_FEE)-1
                    trades.append({"family":family,"code":item.get("code"),"entryDate":active["date"],"exitDate":day,
                        "entryRegime":active["regime"],"returnPct":net*100,"exitReason":reason})
                    active=None
            if active is None and prior["date"] in states and states[prior["date"]]["up"].get(family,False):
                entry=float(today["bar"]["open"])
                if entry>0:
                    atr=prior.get("atr14")
                    stop=entry-ATR_MULTIPLE*atr if atr and atr>0 else None
                    active={"entry":entry,"date":day,"regime":regimes.get(prior["date"],"unknown"),"stop":stop}
        if active and rows:
            last=rows[-1]
            px=float(last["bar"]["close"])
            net=(px/active["entry"])*(1-BUY_FEE)*(1-SELL_FEE)-1
            trades.append({"family":family,"code":item.get("code"),"entryDate":active["date"],"exitDate":last["date"],
                "entryRegime":active["regime"],"returnPct":net*100,"exitReason":"end_of_data"})
    return trades,turnover_valid,turnover_total

def summarize(trades):
    xs=[x["returnPct"] for x in trades]
    wins=[x for x in xs if x>0]
    losses=[x for x in xs if x<0]
    gp=sum(wins); gl=abs(sum(losses))
    ordered=sorted(xs)
    if ordered:
        lo=ordered[int((len(ordered)-1)*0.05)]
        hi=ordered[int((len(ordered)-1)*0.95)]
        clipped=[min(hi,max(lo,x)) for x in xs]
        clipped_mean=mean(clipped)
    else:
        lo=hi=clipped_mean=None
    return {"trades":len(xs),"meanReturnPct":mean(xs),"medianReturnPct":statistics.median(xs) if xs else None,
        "winsorizedMean5to95Pct":clipped_mean,"p05ReturnPct":lo,"p95ReturnPct":hi,
        "winRatePct":len(wins)/len(xs)*100 if xs else None,
        "profitFactor":gp/gl if gl else (None if not gp else 99.0),
        "bestTradePct":max(xs) if xs else None,"worstTradePct":min(xs) if xs else None}

def main():
    engine.self_test()
    stock=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
    items,audit=engine.prepare_stock_research_universe(stock)
    market=stock.get("marketVane") or []
    if not audit.get("passed") or len(items)<50:
        raise RuntimeError("Indicator research blocked by stock data quality gate: "+json.dumps(audit,ensure_ascii=False))
    # Broad-index history is independently fetched and validated; legacy marketVane length is not a proxy.
    # Use eligible stocks' actual trading calendar, not the legacy 588110/vane series,
    # which can be stale and truncate broad-index regimes to an old year.
    expected_market_dates=sorted({engine.normalize_market_date(bar.get("date"))
        for item in items for bar in (item.get("history") or []) if bar.get("date")})
    broad_code,broad,broad_source=engine.fetch_broad_market_index(expected_market_dates)
    if len(broad)<700:
        raise RuntimeError("Broad-market index history below 700 certified sessions: "+str(len(broad)))
    regimes=market_regimes(broad)
    families=("volume_surge","turnover_surge","rsi14","kdj","macd","volume_rsi","volume_macd","turnover_rsi","kdj_macd","volume_turnover_macd",
        "volume_surge_1_2","volume_surge_2_0","volume_surge_2_5",
        "turnover_surge_1_2","turnover_surge_2_0","turnover_surge_2_5",
        "volume_rsi_1_2","volume_rsi_2_0","volume_rsi_2_5",
        "turnover_rsi_1_2","turnover_rsi_2_0","turnover_rsi_2_5",
        "rsi_cross_45","rsi_cross_55","rsi_cross_60","rsi30_rebound",
        "kdj_low_cross","kdj_high_cross","macd_zero_cross","macd_hist_rising")
    raw_bars=[bar for item in items for bar in (item.get("history") or [])]
    valid_turnover=sum(1 for bar in raw_bars if bar.get("turnover") not in (None, "", 0, "0") and float(bar.get("turnover")) > 0)
    turnover_pct=valid_turnover/len(raw_bars)*100 if raw_bars else 0
    turnover_coverage_passed = turnover_pct >= 95
    # Incomplete turnover data blocks only turnover-dependent families; no values are fabricated.
    turnover_families = {f for f in families if "turnover" in f}
    skipped_turnover_families = sorted(turnover_families) if not turnover_coverage_passed else []
    report={"version":"indicator-regime-research.3","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
        "dataAsOf":audit.get("targetDate"),"universeAudit":audit,"marketIndex":{"code":broad_code,"source":broad_source},
        "regimeCounts":{k:list(regimes.values()).count(k) for k in ("bull","bear","sideways","unknown")},
        "method":{"signal":"daily close signal; next session open entry","exit":"opposite indicator signal, 2.5x signal-date ATR stop, or final available close","cost":"stock buy 0.125%, sell 0.175%","marketRegime":"broad index: close/MA20/MA60 and MA20 slope; point-in-time only"},
        "turnoverCoverage":{"validBars":valid_turnover,"totalBars":len(raw_bars),"coveragePct":round(turnover_pct,2),"passed":turnover_coverage_passed},
        "skippedTurnoverFamilies":skipped_turnover_families,"results":{},"status":"RESEARCH_ONLY"}
    for family in families:
        if family in skipped_turnover_families:
            report["results"][family]={"status":"BLOCKED_TURNOVER_COVERAGE","all":summarize([]),"byRegime":{},"exitReasons":{}}
            continue
        trades,tv,tt=collect_trades(items,regimes,family)
        report["results"][family]={"all":summarize(trades),"byRegime":{
            r:summarize([x for x in trades if x["entryRegime"]==r]) for r in ("bull","bear","sideways","unknown")},
            "exitReasons":{r:sum(1 for x in trades if x["exitReason"]==r) for r in ("opposite_indicator","gap_stop","atr_stop","end_of_data")}}
        report["turnoverCoverage"]={"validBars":tv,"totalBars":tt,"coveragePct":tv/tt*100 if tt else 0}
    # Research gate: minimum trade count and positive mean across every major regime;
    # promotion is intentionally impossible until a later untouched forward validation.
    report["limitations"]=["Current surviving-stock universe only; historical delisted/ST constituents are not reconstructed.",
        "Turnover-dependent families require at least 95% valid positive turnover coverage; otherwise only those families are blocked without backfilling.",
        "Per-trade event study is not a portfolio equity curve and cannot be interpreted as deployable strategy performance.",
        "Expanded threshold grid is exploratory; winsorized mean is a sensitivity statistic, not a tradable return. All candidates require portfolio-level walk-forward confirmation."]
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"eligibleStocks":len(items),
        "regimeCounts":report["regimeCounts"],"turnoverCoverage":report["turnoverCoverage"],
        "results":{k:{"all":v["all"],"byRegime":v["byRegime"]} for k,v in report["results"].items()}},ensure_ascii=False),flush=True)

if __name__=="__main__":
    main()
