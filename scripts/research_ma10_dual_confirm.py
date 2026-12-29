#!/usr/bin/env python3
"""Two-consecutive-close MA10 entry/exit portfolio research (research iteration 1).

MA10 is the only entry/exit trigger. Optional indicators are entry filters only;
they never replace, delay, or override the dual-day MA10 exit.
Signals are confirmed at close and executed at the next session open.
"""
import datetime as dt
import json, math, statistics
from pathlib import Path
import research_indicator_regimes as ind
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"ma10-dual-confirm-research.json"
BUY_FEE=0.00125
SELL_FEE=0.00175
SLIPPAGE=0.001
MAX_POSITIONS=4
START=1.0

def mean(xs):
    return sum(xs)/len(xs) if xs else None

def features_for(item):
    rows,_,_=ind.build_features(item.get("history") or [])
    out=[]
    closes=[float(x["close"]) for x in rows]
    ma10=[mean(closes[max(0,i-9):i+1]) if i>=9 else None for i in range(len(rows))]
    for i,row in enumerate(rows):
        above=ma10[i] is not None and closes[i]>ma10[i]
        prev_above=i>0 and ma10[i-1] is not None and closes[i-1]>ma10[i-1]
        prev2_above=i>1 and ma10[i-2] is not None and closes[i-2]>ma10[i-2]
        below=ma10[i] is not None and closes[i]<ma10[i]
        prev_below=i>0 and ma10[i-1] is not None and closes[i-1]<ma10[i-1]
        prev2_below=i>1 and ma10[i-2] is not None and closes[i-2]<ma10[i-2]
        row["ma10"]=ma10[i]
        row["ma10_buy"]=bool(above and prev_above and not (prev_above and prev2_above))
        row["ma10_sell"]=bool(below and prev_below and not (prev_below and prev2_below))
        row["rsi_filter"]=row.get("rsi14") is not None and row["rsi14"]>=50
        row["kdj_filter"]=row.get("k") is not None and row.get("d") is not None and row["k"]>row["d"] and (row.get("j") is None or row["j"]<80)
        row["macd_filter"]=row.get("dif") is not None and row.get("dea") is not None and row["dif"]>row["dea"]
        row["volume_filter"]=row.get("volume_ratio20") is not None and row["volume_ratio20"]>=1.5
        row["turnover_filter"]=row.get("turnover_ratio20") is not None and row["turnover_ratio20"]>=1.5
        row["rsi_kdj_macd_filter"]=row["rsi_filter"] and row["kdj_filter"] and row["macd_filter"]
        row["volume_macd_filter"]=row["volume_filter"] and row["macd_filter"]
        row["volume_turnover_filter"]=row["volume_filter"] and row["turnover_filter"]
        out.append(row)
    return out

def run_portfolio(by_code, dates, regimes, filter_name, cost_mult=1.0):
    cash=START
    positions={}
    equity=[]
    trades=[]
    daily_regime={}
    buy_signals=sell_signals=blocked_buys=blocked_sells=0
    buy_fee=BUY_FEE*cost_mult
    sell_cost=(SELL_FEE+SLIPPAGE)*cost_mult
    buy_slip=SLIPPAGE*cost_mult
    for idx,day in enumerate(dates):
        prev_day=dates[idx-1] if idx else None
        # Execute MA10 sell confirmations from the previous close at today's open.
        for code,pos in list(positions.items()):
            row=by_code.get(code,{}).get(day)
            if not row: continue
            sig=by_code[code].get(prev_day) if prev_day else None
            if sig and sig["ma10_sell"]:
                sell_signals+=1
                bar=row["bar"]
                op=float(bar.get("open") or row["close"])
                prevclose=float(sig["close"])
                close=float(bar.get("close") or row["close"])
                if prevclose>0 and op<=prevclose*0.905 and close<=prevclose*0.905:
                    blocked_sells+=1
                    pos["pending_exit"]=True
                else:
                    proceeds=pos["shares"]*op*(1-sell_cost)
                    cash+=proceeds
                    trades.append({"code":code,"entryDate":pos["entryDate"],"exitDate":day,
                      "returnPct":(proceeds/pos["capital"]-1)*100,"exitReason":"dual_day_ma10_break"})
                    del positions[code]
            elif pos.get("pending_exit"):
                bar=row["bar"]
                op=float(bar.get("open") or row["close"])
                prevclose=pos.get("prev_close",op)
                close=float(bar.get("close") or row["close"])
                if not (prevclose>0 and op<=prevclose*0.905 and close<=prevclose*0.905):
                    proceeds=pos["shares"]*op*(1-sell_cost)
                    cash+=proceeds
                    trades.append({"code":code,"entryDate":pos["entryDate"],"exitDate":day,
                      "returnPct":(proceeds/pos["capital"]-1)*100,"exitReason":"delayed_dual_day_ma10_break"})
                    del positions[code]
            if code in positions:
                positions[code]["prev_close"]=float(row["close"])
        # Entry filters are evaluated on the signal date only; MA10 remains the trigger.
        candidates=[]
        if prev_day:
            for code,series in by_code.items():
                if code in positions: continue
                sig=series.get(prev_day)
                today_row=series.get(day)
                if not sig or not today_row or not sig["ma10_buy"]: continue
                buy_signals+=1
                if filter_name!="base" and not sig.get(filter_name,False): continue
                candidates.append((code,sig,today_row))
        candidates.sort(key=lambda x:x[0])
        for code,sig,today_row in candidates:
            if len(positions)>=MAX_POSITIONS or cash<START/MAX_POSITIONS: break
            bar=today_row["bar"]
            op=float(bar.get("open") or today_row["close"])
            prevclose=float(sig["close"])
            if prevclose>0 and op>=prevclose*1.095:
                blocked_buys+=1
                continue
            capital=min(cash,START/MAX_POSITIONS)
            fill=op*(1+buy_slip)
            fee=capital*buy_fee
            shares=(capital-fee)/fill
            cash-=capital
            positions[code]={"entryDate":day,"capital":capital,"shares":shares,
              "prev_close":float(bar.get("close") or today_row["close"]),"pending_exit":False}
        nav=cash
        for code,pos in positions.items():
            row=by_code.get(code,{}).get(day)
            if row:
                nav+=pos["shares"]*float(row["close"])*(1-sell_cost)
            else:
                nav+=pos["capital"]
        equity.append(nav)
        daily_regime[day]=regimes.get(day,"unknown")
    # Liquidate remaining positions at final close for comparable realized results.
    if dates:
        last=dates[-1]
        for code,pos in list(positions.items()):
            row=by_code.get(code,{}).get(last)
            px=float(row["close"]) if row else pos["capital"]/max(pos["shares"],1e-12)
            proceeds=pos["shares"]*px*(1-sell_cost)
            trades.append({"code":code,"entryDate":pos["entryDate"],"exitDate":last,
              "returnPct":(proceeds/pos["capital"]-1)*100,"exitReason":"end_of_sample"})
    daily_returns=[]
    prev=START
    for v in equity:
        daily_returns.append(v/prev-1 if prev>0 else 0)
        prev=v
    total=(equity[-1]/START-1)*100 if equity else None
    years=max(len(equity)/252,1/252)
    cagr=((equity[-1]/START)**(1/years)-1)*100 if equity and equity[-1]>0 else -100
    peak=START; mdd=0.0; ddlen=0; maxdd=0
    for v in equity:
        peak=max(peak,v)
        dd=v/peak-1 if peak else 0
        mdd=min(mdd,dd)
        if dd<0: ddlen+=1; maxdd=max(maxdd,ddlen)
        else: ddlen=0
    vol=statistics.pstdev(daily_returns)*math.sqrt(252) if len(daily_returns)>1 else 0
    sharpe=statistics.mean(daily_returns)*252/vol if vol>0 else None
    wins=[t["returnPct"] for t in trades if t["returnPct"]>0]
    losses=[t["returnPct"] for t in trades if t["returnPct"]<0]
    gp=sum(wins); gl=abs(sum(losses))
    yearly={}
    for year in sorted({d[:4] for d in dates}):
        vals=[daily_returns[i] for i,d in enumerate(dates) if d.startswith(year)]
        yearly[year]=round((math.prod(1+x for x in vals)-1)*100,2)
    regime_returns={}
    for rg in ("bull","bear","sideways","unknown"):
        vals=[daily_returns[i] for i,d in enumerate(dates) if daily_regime.get(d)==rg]
        regime_returns[rg]=round((math.prod(1+x for x in vals)-1)*100,2) if vals else None
    # Chronological diagnostic folds use the continuous equity curve (no capital reset).
    folds={}
    for label,start,end in (("2023_2024","2023","2024"),("2025","2025","2025"),("2026","2026","2026")):
        ix=[i for i,d in enumerate(dates) if start<=d[:4]<=end]
        if ix:
            vals=[daily_returns[i] for i in ix]
            folds[label]={"sessions":len(ix),"returnPct":round((math.prod(1+x for x in vals)-1)*100,2)}
    return {"totalReturnPct":round(total,3),"annualizedReturnPct":round(cagr,3),
      "maxDrawdownPct":round(mdd*100,3),"sharpe":round(sharpe,3) if sharpe is not None else None,
      "calmar":round(cagr/abs(mdd*100),3) if mdd<0 else None,"trades":len(trades),
      "winRatePct":round(len(wins)/len(trades)*100,2) if trades else 0,
      "profitFactor":round(gp/gl,3) if gl else (99 if gp else None),
      "maxDrawdownDurationSessions":maxdd,"yearlyReturnsPct":yearly,
      "marketRegimeReturnsPct":regime_returns,"chronologicalFolds":folds,
      "buySignals":buy_signals,"sellSignals":sell_signals,"blockedBuys":blocked_buys,
      "blockedSells":blocked_sells,"exitReasons":{k:sum(t["exitReason"]==k for t in trades) for k in ("dual_day_ma10_break","delayed_dual_day_ma10_break","end_of_sample")}}

def main():
    stock=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
    items,audit=engine.prepare_stock_research_universe(stock)
    if not audit.get("passed") or len(items)<50:
        raise RuntimeError("Universe quality gate failed: "+json.dumps(audit,ensure_ascii=False))
    market=stock.get("marketVane") or []
    broad_code,broad,source=engine.fetch_broad_market_index([x.get("date") for x in market])
    regimes=ind.market_regimes(broad)
    by_code={}; all_dates=set(); signal_counts={"buy":0,"sell":0}
    for item in items:
        rows=features_for(item)
        series={x["date"]:x for x in rows}
        by_code[item["code"]]=series
        signal_counts["buy"]+=sum(x["ma10_buy"] for x in rows)
        signal_counts["sell"]+=sum(x["ma10_sell"] for x in rows)
        all_dates.update(series)
    dates=sorted(d for d in all_dates if d in regimes)
    variants={
      "base":"base",
      "RSI>=50":"rsi_filter",
      "KDJ多头":"kdj_filter",
      "MACD多头":"macd_filter",
      "量比>=1.5":"volume_filter",
      "换手率比>=1.5":"turnover_filter",
      "RSI+KDJ+MACD":"rsi_kdj_macd_filter",
      "量比+MACD":"volume_macd_filter",
      "量比+换手率":"volume_turnover_filter"
    }
    results={}
    for label,key in variants.items():
        results[label]={"baseCost":run_portfolio(by_code,dates,regimes,key,1.0),
          "cost1_5x":run_portfolio(by_code,dates,regimes,key,1.5),
          "cost2x":run_portfolio(by_code,dates,regimes,key,2.0)}
    ranking=sorted([{"variant":k,**v["baseCost"]} for k,v in results.items()],
      key=lambda x:(x["sharpe"] if x["sharpe"] is not None else -999,x["maxDrawdownPct"]))
    report={"version":"ma10-dual-confirm-research.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":audit.get("targetDate"),"universeAudit":audit,
      "method":{"entry":"two consecutive daily closes above their own MA10; signal on second close; execute next session open",
      "exit":"two consecutive daily closes below their own MA10; signal on second close; execute next session open",
      "auxiliaryFilters":"optional indicators filter entries only; they never replace or delay MA10 exit",
      "ma10":"simple moving average of the latest 10 closes, including current close",
      "costs":"buy fee 0.125%, sell fee 0.175%, 0.1% slippage each side; cost pressure tests at 1.5x and 2x",
      "execution":"one stock position at a time per code; portfolio max four simultaneous names; fixed 25% initial-capital slots; approximate 9.5% sealed limit-up/down block",
      "lookahead":"signals confirmed at close, earliest fill next trading session open"},
      "signalCounts":signal_counts,"eligibleStocks":len(items),"sessions":len(dates),
      "results":results,"sharpeRanking":ranking,
      "limitations":["Current surviving-stock universe only; historical delisted/ST constituents are not reconstructed.",
      "Limit-up/down block is an approximate 9.5% rule, not exchange/ST-specific historical limits.",
      "Daily bars cannot model intraday execution, queue priority, or exact T+1 sellability for all edge cases.",
      "2023-2026 periods have been explored previously; chronological folds are diagnostics, not an untouched final out-of-sample test.",
      "The estimated broad-market regime uses current available broad-index history; historical constituent bias remains."],
      "status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],
      "eligibleStocks":len(items),"sessions":len(dates),"signalCounts":signal_counts,
      "ranking":[{k:x.get(k) for k in ("variant","annualizedReturnPct","maxDrawdownPct","sharpe","trades","winRatePct","profitFactor")} for x in ranking]},ensure_ascii=False),flush=True)

if __name__=="__main__":
    main()
