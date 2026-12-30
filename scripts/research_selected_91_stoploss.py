#!/usr/bin/env python3
"""Matched V20 stop-loss study on the 91-stock universe; research only."""
import datetime as dt, json, math, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_indicator_regimes as ind
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-stoploss-backtest.json"
V20_NAME="V20_R01_T01_W01_S0.40"
STOP_LEVELS=[None,0.03,0.04,0.05,0.06,0.07,0.08,0.09,0.10,0.11,0.12]

def build_rows(bars):
    rows0,valid_turn,total_turn=ind.build_features(bars)
    closes=[float(x["close"]) for x in bars]
    turnover_values=[]
    for bar in bars:
        try:
            tv=float(bar.get("turnover") or 0)
            turnover_values.append(tv if tv>0 else None)
        except (TypeError,ValueError):
            turnover_values.append(None)
    rows=[]
    for i,f in enumerate(rows0):
        ma10=sum(closes[i-9:i+1])/10 if i>=9 else None
        ma20=sum(closes[i-19:i+1])/20 if i>=19 else None
        ma60=sum(closes[i-59:i+1])/60 if i>=59 else None
        prev=f.get("prev") or {}
        hist=f.get("hist"); dif=f.get("dif"); dea=f.get("dea"); k=f.get("k"); d=f.get("d")
        op=float(f["bar"].get("open") or f["close"])
        hi=float(f["bar"].get("high") or f["close"])
        lo=float(f["bar"].get("low") or f["close"])
        atr=f.get("atr14")
        clv=(f["close"]-lo)/(hi-lo) if hi>lo else 0.5
        ma10_gap=(f["close"]/ma10-1)*100 if ma10 else None
        ret5=(f["close"]/closes[i-5]-1)*100 if i>=5 and closes[i-5]>0 else None
        ret3=(f["close"]/closes[i-3]-1)*100 if i>=3 and closes[i-3]>0 else None
        ret7=(f["close"]/closes[i-7]-1)*100 if i>=7 and closes[i-7]>0 else None
        ret20=(f["close"]/closes[i-20]-1)*100 if i>=20 and closes[i-20]>0 else None
        ma5=sum(closes[i-4:i+1])/5 if i>=4 else None
        amount_vals=[float(bars[j].get("amount") or 0) for j in range(max(0,i-19),i+1) if float(bars[j].get("amount") or 0)>0]
        amount20=sum(amount_vals)/len(amount_vals) if amount_vals else None
        daily_returns=[closes[j]/closes[j-1]-1 for j in range(max(1,i-20),i+1) if closes[j-1]>0]
        volatility=statistics.pstdev(daily_returns)*math.sqrt(250)*100 if len(daily_returns)>1 else None
        vr=f.get("volume_ratio20")
        prior_turnover=[v for v in turnover_values[max(0,i-20):i] if v is not None]
        current_turnover=turnover_values[i] if i<len(turnover_values) else None
        turnover_ratio=(current_turnover/(sum(prior_turnover)/len(prior_turnover))) if current_turnover is not None and len(prior_turnover)==20 and sum(prior_turnover)>0 else None
        rows.append({"date":f["date"],"bar":f["bar"],"close":f["close"],"ma10":ma10,"ma20":ma20,"ma60":ma60,
          "rsi":f.get("rsi14"),"vr":vr,"tr":turnover_ratio,
          "macd_rising":hist is not None and prev.get("hist") is not None and hist>prev["hist"],
          "macd_bull":dif is not None and dea is not None and dif>dea,
          "macd_hist_positive":hist is not None and hist>0,
          "rsi_rising":f.get("rsi14") is not None and prev.get("rsi14") is not None and f["rsi14"]>prev["rsi14"],
          "kdj_bull":k is not None and d is not None and k>d,
          "trend_bull":ma20 is not None and ma60 is not None and f["close"]>ma20 and ma20>ma60,
          "bullish_volume":vr is not None and vr>=1.2 and f["close"]>op,
          "clv":clv,"body_atr":(f["close"]-op)/atr if atr and atr>0 else None,
          "atr_pct":(atr/f["close"]*100) if atr and f["close"]>0 else None,
          "ma10_gap":ma10_gap,"ret5":ret5,"ret3":ret3,"ret7":ret7,"ret20":ret20,
          "ma5":ma5,"amount20":amount20,"volatility":volatility,"turnover_raw":float(f["bar"].get("turnover") or 0) or None,
          "kdj_score":None,"k":k,"d":d})
    return rows,valid_turn,total_turn

def simulate(rows, code, filt, stop_pct):
    buy_exec,sell_exec=base.build_trade_signals(rows)
    limit_pct=0.195 if str(code).startswith(("300","688")) else 0.095
    cash=1.0; shares=0.0; active=None; eq=[]; trades=[]
    skipped=missing_open=blocked_up=blocked_down=stop_exits=0
    pending_exit=False; pending_stop=False
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open"))
        except (TypeError,ValueError): op=0.0
        prev_close=rows[i-1]["close"] if i else None
        if active and (day in sell_exec or pending_exit or pending_stop):
            if op<=0 or prev_close is None:
                missing_open+=1; pending_exit=True
            else:
                lower=prev_close*(1-limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked_down=(op<=lower*1.001 and high<=lower*1.001 and low>=lower*0.999)
                if locked_down:
                    blocked_down+=1; pending_exit=True
                else:
                    proceeds=shares*op*(1-base.SELL_COST)
                    trades.append((proceeds/active["entryCapital"]-1)*100)
                    cash+=proceeds; shares=0.0; active=None; sold=True
                    if pending_stop: stop_exits+=1
                    pending_exit=False; pending_stop=False
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates:
                sig=candidates[0]
                if filt(sig):
                    if op<=0 or prev_close is None: missing_open+=1
                    else:
                        upper=prev_close*(1+limit_pct)
                        high=float(row["bar"].get("high") or row["close"])
                        low=float(row["bar"].get("low") or row["close"])
                        locked_up=(op>=upper*0.999 and low>=upper*0.999 and high<=upper*1.001)
                        if locked_up: blocked_up+=1
                        else:
                            shares=cash/(op*(1+base.BUY_COST))
                            active={"entryCapital":cash,"entryDate":day,"entryPrice":op}
                            cash=0.0
                else: skipped+=1
        nav=cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0.0)
        eq.append(nav)
        # A completed daily close confirms the stop; execution is deferred to the next session open.
        if active and stop_pct is not None and row["close"]<=active["entryPrice"]*(1-stop_pct):
            pending_stop=True
    if active and rows:
        last=rows[-1]; proceeds=shares*last["close"]*(1-base.SELL_COST)
        trades.append((proceeds/active["entryCapital"]-1)*100)
    out=base.calc_stats(eq,trades,len(rows))
    out.update({"stopLossExecutions":stop_exits,"blockedLimitUpBuys":blocked_up,
      "blockedLimitDownSells":blocked_down,"missingOpenExecutions":missing_open,
      "filteredSignalsSkipped":skipped})
    return out

def median_summary(rows):
    vals=[x for x in rows if x.get("status")=="ELIGIBLE" and x.get("bars",0)>=260]
    keys=["totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct"]
    out={"stocksTested":len(vals),"positiveStocks":sum(x["metrics"]["totalReturnPct"]>0 for x in vals)}
    for k in keys:
        z=[x["metrics"].get(k) for x in vals if x["metrics"].get(k) is not None]
        out["median"+k[0].upper()+k[1:]]=round(statistics.median(z),3 if k=="sharpe" else 2) if z else None
    out["totalTrades"]=sum(x["metrics"].get("trades",0) for x in vals)
    out["stopLossExecutions"]=sum(x["metrics"].get("stopLossExecutions",0) for x in vals)
    return out

def main():
    raw_text=SRC.read_text(encoding="utf-8")
    if raw_text.endswith("\\n"):
        raw_text=raw_text[:-2]
    raw=json.loads(raw_text)
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    if len(items)!=91: raise RuntimeError(f"Expected 91 stocks, got {len(items)}")
    filt=base.V20_FILTERS[V20_NAME]
    per_level={(str(x) if x is not None else "no_stop"):[] for x in STOP_LEVELS}
    audit=[]
    for item in items:
        code=str(item["code"]); bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("非前复权")
        if item.get("dataStatus"): reasons.append("数据源标记异常/缓存降级")
        if len(bars)<260: reasons.append("历史不足260根，短样本")
        if not bars:
            audit.append({"code":code,"name":item.get("name"),"bars":0,"status":"EXCLUDED","reasons":reasons}); continue
        try:
            rows,valid_turn,total_turn=build_rows(bars)
            status="ELIGIBLE" if not reasons else ("LIMITED_HISTORY" if len(bars)<260 and len(reasons)==1 else "EXCLUDED")
            for stop in STOP_LEVELS:
                label=str(stop) if stop is not None else "no_stop"
                metrics=simulate(rows,code,filt,stop)
                per_level[label].append({"code":code,"name":item.get("name"),"bars":len(bars),"status":status,"metrics":metrics})
            audit.append({"code":code,"name":item.get("name"),"bars":len(bars),"status":status,"reasons":reasons,
              "turnoverCoveragePct":round(valid_turn/total_turn*100,2) if total_turn else 0})
        except Exception as e:
            audit.append({"code":code,"name":item.get("name"),"bars":len(bars),"status":"ERROR","reasons":[str(e)]})
    # Second-round half-point refinement around the strongest broad-sweep Sharpe levels.
    first_summaries={k:median_summary(v) for k,v in per_level.items()}
    first_ranked=sorted([(k,v) for k,v in first_summaries.items() if k!="no_stop"],
      key=lambda kv:(kv[1].get("medianSharpe") if kv[1].get("medianSharpe") is not None else -999,
                     kv[1].get("medianMaxDrawdownPct") if kv[1].get("medianMaxDrawdownPct") is not None else -999),reverse=True)
    refine_levels=sorted({round(max(0.02,min(0.14,float(k)+delta)),3) for k,_ in first_ranked[:3] for delta in (-0.01,-0.005,0.005,0.01)})
    for item in items:
        code=str(item["code"]); bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if len(bars)<260 or item.get("adjustment")!="前复权" or item.get("dataStatus") or not bars:
            continue
        rows,_,_=build_rows(bars)
        for stop in refine_levels:
            label=f"{stop:.3f}"
            metrics=simulate(rows,code,filt,stop)
            per_level.setdefault(label,[]).append({"code":code,"name":item.get("name"),"bars":len(bars),"status":"ELIGIBLE","metrics":metrics})
    summaries={k:median_summary(v) for k,v in per_level.items()}
    baseline=summaries["no_stop"]
    ranked=[]
    for k,v in summaries.items():
        ranked.append({"stopLoss":None if k=="no_stop" else float(k),**v,
          "drawdownImprovementPp":round(v["medianMaxDrawdownPct"]-baseline["medianMaxDrawdownPct"],2) if v.get("medianMaxDrawdownPct") is not None else None,
          "returnChangePp":round(v["medianTotalReturnPct"]-baseline["medianTotalReturnPct"],2) if v.get("medianTotalReturnPct") is not None else None})
    ranked.sort(key=lambda x: (x.get("medianSharpe") if x.get("medianSharpe") is not None else -999,
      x.get("medianMaxDrawdownPct") if x.get("medianMaxDrawdownPct") is not None else -999),reverse=True)
    report={"version":"selected-91-stoploss.1.0","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"requestedStocks":91,"method":{
      "entry":"V20_R01_T01_W01_S0.40; identical V20 confirmed-MA10 entry signals and filter for all variants.",
      "normalExit":"Two consecutive closes below MA10; execute next session open.",
      "stop":"Close at/below entry price*(1-stop threshold) confirms stop; execute next session open. Gap-down uses actual open. Locked limit-down delays execution until executable open.",
      "levels":[None,0.03,0.04,0.05,0.06,0.07,0.08,0.09,0.10,0.11,0.12],\n      "refinementRounds":["R1 broad 3%-12% sweep","R2 half-point local refinement"],
      "refinement":"Broad 3%-12% stop sweep, followed by half-percentage-point refinement around the top three Sharpe candidates; MA10 exit remains active.",
      "costs":{"buy":base.BUY_COST,"sell":base.SELL_COST,"commissionEachSide":0.00025,"transferEachSide":0.00001,"stampDutySell":0.0005,"slippageEachSide":0.001},
      "unit":"Each stock is independently backtested with the same capital-normalized single-stock simulator; statistics are cross-stock medians, not a combined portfolio.",
      "limitations":["Current user-selected universe; survivorship bias remains.","Limit-up/down and ST-specific price limits are approximated.","Minimum RMB 5 commission and market impact are not fully modeled."]},
      "universe":{"requested":91,"audited":len(audit),"eligibleFullHistory":sum(x["status"]=="ELIGIBLE" for x in audit),
        "limitedHistory":sum(x["status"]=="LIMITED_HISTORY" for x in audit),"errors":sum(x["status"]=="ERROR" for x in audit)},
      "summaryByStopLoss":summaries,"rankingBySharpe":ranked,"stocksByStopLoss":per_level,"dataQualityAudit":audit,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"universe":report["universe"],
      "summaryByStopLoss":summaries,"rankingBySharpe":ranked},ensure_ascii=False),flush=True)

if __name__=="__main__": main()
