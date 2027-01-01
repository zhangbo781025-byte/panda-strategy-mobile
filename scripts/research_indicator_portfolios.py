#!/usr/bin/env python3
"""Portfolio-level indicator research; daily-close signals, next-open execution."""
import datetime as dt
import json, math, statistics
from pathlib import Path
import research_indicator_regimes as ind
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"indicator-portfolio-research.json"
BUY_FEE=0.00125
SELL_FEE=0.00175
SLIPPAGE=0.001
MAX_POSITIONS=4
START=1.0

def stats(equity, dates, trades, regimes_by_date, open_positions):
    # Equity contains end-of-session liquidation NAV. Each daily return is
    # attributed only to that session's regime; no spanning across regimes.
    rets=[]
    prev=START
    daily=[]
    for value in equity:
        r=value/prev-1 if prev>0 else 0.0
        rets.append(r); daily.append(r); prev=value
    total=(equity[-1]/START-1)*100 if equity else None
    years=max(len(rets)/252,1/252)
    cagr=((equity[-1]/START)**(1/years)-1)*100 if equity and equity[-1]>0 else -100
    peak=START; mdd=0; ddlen=0; maxddlen=0
    for v in equity:
        peak=max(peak,v)
        dd=v/peak-1 if peak else 0
        mdd=min(mdd,dd)
        if dd<0: ddlen+=1; maxddlen=max(maxddlen,ddlen)
        else: ddlen=0
    vol=statistics.pstdev(rets)*math.sqrt(252) if len(rets)>1 else 0
    sharpe=(statistics.mean(rets)*252)/vol if vol>0 else None
    wins=[t["returnPct"] for t in trades if t["returnPct"]>0]
    losses=[t["returnPct"] for t in trades if t["returnPct"]<0]
    gp=sum(wins); gl=abs(sum(losses))
    byreg={}
    for rg in ("bull","bear","sideways","unknown"):
        group=[daily[i] for i,d in enumerate(dates) if i<len(daily) and regimes_by_date.get(d)==rg]
        byreg[rg]=round(((math.prod(1+x for x in group)-1)*100),2) if group else None
    yearly={}
    for y in sorted({d[:4] for d in dates}):
        group=[daily[i] for i,d in enumerate(dates) if i<len(daily) and d.startswith(y)]
        yearly[y]=round((math.prod(1+x for x in group)-1)*100,2) if group else None
    return {"totalReturnPct":round(total,3),"annualizedReturnPct":round(cagr,3),
      "maxDrawdownPct":round(mdd*100,3),"sharpe":round(sharpe,3) if sharpe is not None else None,
      "calmar":round(cagr/abs(mdd*100),3) if mdd<0 else None,
      "trades":len(trades),"winRatePct":round(len(wins)/len(trades)*100,2) if trades else 0,
      "profitFactor":round(gp/gl,3) if gl else (99 if gp else None),
      "maxDrawdownDurationSessions":maxddlen,"openPositionsAtEnd":open_positions,
      "marketRegimeReturnsPct":byreg,"calendarYearReturnsPct":yearly}

def rank_score(row):
    vals=[]
    for k,scale in (("volume_ratio20",3),("turnover_ratio20",3),("rsi14",100),("hist",1)):
        x=row.get(k)
        if x is not None:
            vals.append(min(abs(float(x))/scale,3))
    return sum(vals)/len(vals) if vals else 0

def run_portfolio(name, components, regime_filter, dates, by_code, regimes):
    cash=START; positions={}; equity=[]; trades=[]; previous_date=None
    for day in dates:
        # Execute exits using information known at the prior close.
        for code,pos in list(positions.items()):
            row=by_code.get(code,{}).get(day)
            if not row: continue
            bar=row["bar"]; op=float(bar.get("open") or row["close"])
            low=float(bar.get("low") or row["close"])
            prevclose=pos["prev_close"]
            state=pos["states"].get(previous_date,{})
            downs=state.get("down",{})
            reverse=any(downs.get(x,False) for x in components)
            stop=pos["stop"]
            exit_px=None; reason=None
            if reverse: exit_px=op; reason="indicator_reverse"
            elif stop is not None and op<=stop: exit_px=op; reason="gap_stop"
            elif stop is not None and low<=stop: exit_px=stop; reason="atr_stop"
            if exit_px is not None:
                # Conservative approximation: a sealed limit-down session is not sellable.
                if prevclose and op<=prevclose*0.905 and float(bar.get("close") or 0)<=prevclose*0.905:
                    pos["prev_close"]=float(bar.get("close") or prevclose)
                    continue
                proceeds=pos["shares"]*exit_px*(1-SELL_FEE-SLIPPAGE)
                cash+=proceeds
                trades.append({"code":code,"entryDate":pos["entryDate"],"exitDate":day,
                    "returnPct":(proceeds/pos["capital"]-1)*100,"reason":reason})
                del positions[code]
            else:
                pos["prev_close"]=float(bar.get("close") or row["close"])
        # Entries use only prior-close signals and execute at today's open.
        candidates=[]
        if previous_date:
            for code,series in by_code.items():
                if code in positions: continue
                row=series.get(previous_date)
                today=series.get(day)
                if not row or not today: continue
                if regime_filter and regimes.get(previous_date)!=regime_filter: continue
                ups=row["states"].get(previous_date,{}).get("up",{})
                if all(ups.get(x,False) for x in components):
                    candidates.append((rank_score(row),code,today,row))
        candidates.sort(key=lambda x:(-x[0],x[1]))
        for score,code,today,signalrow in candidates:
            if len(positions)>=MAX_POSITIONS: break
            if cash<=0: break
            bar=today["bar"]; op=float(bar.get("open") or today["close"])
            prevclose=float(signalrow["close"])
            # Avoid buying a likely sealed limit-up bar.
            if prevclose>0 and op>=prevclose*1.095: continue
            capital=min(cash, START/MAX_POSITIONS if not positions else max(cash/(MAX_POSITIONS-len(positions)),0))
            if capital<=0 or op<=0: continue
            fill=op*(1+SLIPPAGE)
            fee=capital*BUY_FEE
            invest=capital-fee
            shares=invest/fill
            cash-=capital
            atr=signalrow.get("atr14")
            stop=fill-2.5*atr if atr and atr>0 else None
            positions[code]={"entry":fill,"entryDate":day,"capital":capital,"shares":shares,
                "stop":stop,"prev_close":float(bar.get("close") or today["close"]),
                "states":signalrow["states"]}
        nav=cash
        for code,pos in positions.items():
            row=by_code.get(code,{}).get(day)
            if row:
                nav+=pos["shares"]*float(row["close"])*(1-SELL_FEE-SLIPPAGE)
            else: nav+=pos["capital"]
        equity.append(nav)
        previous_date=day
    # Mark remaining positions to the last available close and charge exit costs.
    if dates:
        last=dates[-1]
        for code,pos in list(positions.items()):
            row=by_code.get(code,{}).get(last)
            px=float(row["close"]) if row else pos["entry"]
            proceeds=pos["shares"]*px*(1-SELL_FEE-SLIPPAGE)
            trades.append({"code":code,"entryDate":pos["entryDate"],"exitDate":last,
                "returnPct":(proceeds/pos["capital"]-1)*100,"reason":"end_mark"})
        positions.clear()
    return stats(equity,dates,trades,regimes,0),equity,trades

def main():
    stock=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
    items,audit=engine.prepare_stock_research_universe(stock)
    if not audit.get("passed") or len(items)<50:
        raise RuntimeError("Universe quality gate failed: "+json.dumps(audit,ensure_ascii=False))
    # Align broad index to stock histories; marketVane is a legacy, independently stale series.
    expected_market_dates=sorted({engine.normalize_market_date(bar.get("date"))
        for item in items for bar in (item.get("history") or []) if bar.get("date")})
    broad_code,broad,source=engine.fetch_broad_market_index(expected_market_dates)
    regimes=ind.market_regimes(broad)
    families=("volume_surge","turnover_surge","rsi14","kdj","macd","volume_rsi","volume_macd",
      "turnover_rsi","kdj_macd","volume_turnover_macd","volume_surge_1_2","volume_surge_2_0",
      "volume_surge_2_5","turnover_surge_1_2","turnover_surge_2_0","turnover_surge_2_5",
      "volume_rsi_1_2","volume_rsi_2_0","volume_rsi_2_5","turnover_rsi_1_2","turnover_rsi_2_0",
      "turnover_rsi_2_5","rsi_cross_45","rsi_cross_55","rsi_cross_60","rsi30_rebound",
      "kdj_low_cross","kdj_high_cross","macd_zero_cross","macd_hist_rising")
    combos={"volume+MACD":["volume_surge","macd"],"volume+RSI":["volume_surge","rsi14"],
      "turnover+RSI":["turnover_surge","rsi14"],"KDJ+MACD":["kdj","macd"],
      "volume+turnover+MACD":["volume_surge","turnover_surge","macd"],
      "volume+RSI+MACD":["volume_surge","rsi14","macd"],
      "turnover+RSI+MACD":["turnover_surge","rsi14","macd"]}
    by_code={}; all_dates=set()
    for item in items:
        rows,_,_=ind.build_features(item.get("history") or [])
        states=ind.signal_states(rows)
        series={}
        for row in rows:
            day=row["date"]; all_dates.add(day)
            row["states"]=states
            series[day]=row
        by_code[item["code"]]=series
    dates=sorted(d for d in all_dates if d in regimes)
    strategies={f:[f] for f in families}
    strategies.update(combos)
    output={}
    for name,components in strategies.items():
        output[name]={}
        for rg in ("all","bull","bear","sideways"):
            filt=None if rg=="all" else rg
            result,_,_=run_portfolio(name,components,filt,dates,by_code,regimes)
            output[name][rg]=result
    ranked=sorted([(v["all"]["annualizedReturnPct"],k,v["all"]) for k,v in output.items()
      if v["all"]["trades"]>=20 and v["all"]["maxDrawdownPct"] is not None],
      key=lambda x:(x[0] if x[0] is not None else -999),reverse=True)
    report={"version":"indicator-portfolio-research.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":audit.get("targetDate"),"universeAudit":audit,"marketIndex":{"code":broad_code,"source":source},
      "method":{"signal":"daily close; next session open","portfolio":"equal capital slots, maximum four concurrent positions; idle cash retained",
      "execution":"buy fee 0.125% is deducted from invested capital; shares are calculated after fee and buy slippage; sell proceeds deduct 0.175% fee and 0.1% slippage; conservative 9.5% limit-up/down execution block approximation",
      "exit":"opposite component signal or 2.5x ATR stop; remaining positions marked to final close",
      "regime":"broad index close/MA20/MA60 and MA20 slope; point-in-time"},
      "results":output,"annualizedReturnRanking":[{"rank":i+1,"strategy":x[1],"annualizedReturnPct":x[0],
      "totalReturnPct":x[2]["totalReturnPct"],"maxDrawdownPct":x[2]["maxDrawdownPct"],"sharpe":x[2]["sharpe"],
      "trades":x[2]["trades"],"winRatePct":x[2]["winRatePct"],"profitFactor":x[2]["profitFactor"]} for i,x in enumerate(ranked)],
      "limitations":["Surviving-stock universe only; historical delisted/ST constituents are not reconstructed.",
      "Limit-up/down block is an approximate conservative rule; exchange-specific price-limit/ST histories are unavailable.",
      "Daily volume/turnover ratios are historical daily ratios, not intraday real-time volume ratio.",
      "Historical periods were used in earlier exploration and are not an untouched final out-of-sample set.",
      "Portfolio simulation is research-grade; corporate actions, suspensions, and exact executable limit prices require further audit."],
      "status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],
      "strategies":len(output),"ranking":report["annualizedReturnRanking"][:12]},ensure_ascii=False),flush=True)

if __name__=="__main__": main()
