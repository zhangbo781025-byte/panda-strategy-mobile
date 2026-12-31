#!/usr/bin/env python3
"""Trade-level execution and drawdown audit for the selected 88-stock 7% stop study."""
import json, statistics
from pathlib import Path
import research_selected_91_stoploss as study
import research_selected_41_ma10 as base
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-stoploss-audit.json"

def audit_one(rows, code, filt, stop_pct=0.07):
    buy_exec,sell_exec=base.build_trade_signals(rows)
    limit_pct=0.195 if str(code).startswith(("300","688")) else 0.095
    cash=1.0; shares=0.0; active=None; eq=[]; trade_log=[]
    pending_exit=False; pending_stop=False; pending_reason=None
    stop_trigger_close=None; stop_trigger_date=None
    blocked_down=missing_open=stop_triggers=0
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open"))
        except (TypeError,ValueError): op=0.0
        prev_close=rows[i-1]["close"] if i else None
        if active and (day in sell_exec or pending_exit or pending_stop):
            if op<=0 or prev_close is None:
                missing_open+=1; pending_exit=True
                if pending_reason is None: pending_reason="missing_open"
            else:
                lower=prev_close*(1-limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked_down=(op<=lower*1.001 and high<=lower*1.001 and low>=lower*0.999)
                if locked_down:
                    blocked_down+=1; pending_exit=True
                    if pending_reason is None: pending_reason="locked_limit_down"
                else:
                    reason="stop" if pending_stop else ("ma10" if day in sell_exec else (pending_reason or "pending_exit"))
                    proceeds=shares*op*(1-base.SELL_COST)
                    ret=(proceeds/active["entryCapital"]-1)*100
                    trade_log.append({"entryDate":active["entryDate"],"entryPrice":round(active["entryPrice"],4),
                      "exitDate":day,"exitPrice":round(op,4),"exitReason":reason,
                      "netReturnPct":round(ret,3),"stopTriggerDate":stop_trigger_date,
                      "stopTriggerClose":round(stop_trigger_close,4) if stop_trigger_close is not None else None,
                      "stopThresholdPct":stop_pct*100 if reason=="stop" else None,
                      "gapBeyondThresholdPp":round(max(0,(-stop_pct*100)-ret),3) if reason=="stop" else None})
                    cash+=proceeds; shares=0.0; active=None; sold=True
                    pending_exit=False; pending_stop=False; pending_reason=None
                    stop_trigger_close=None; stop_trigger_date=None
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates and filt(candidates[0]):
                if op<=0 or prev_close is None: missing_open+=1
                else:
                    upper=prev_close*(1+limit_pct)
                    high=float(row["bar"].get("high") or row["close"])
                    low=float(row["bar"].get("low") or row["close"])
                    locked_up=(op>=upper*0.999 and low>=upper*0.999 and high<=upper*1.001)
                    if not locked_up:
                        entry_capital=cash
                        shares=cash/(op*(1+base.BUY_COST))
                        active={"entryCapital":entry_capital,"entryDate":day,"entryPrice":op}
                        cash=0.0
        nav=cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0.0)
        eq.append(nav)
        if active and row["close"]<=active["entryPrice"]*(1-stop_pct) and not pending_stop:
            pending_stop=True; stop_triggers+=1
            stop_trigger_date=day; stop_trigger_close=row["close"]
    if active and rows:
        last=rows[-1]; proceeds=shares*last["close"]*(1-base.SELL_COST)
        ret=(proceeds/active["entryCapital"]-1)*100
        trade_log.append({"entryDate":active["entryDate"],"entryPrice":round(active["entryPrice"],4),
          "exitDate":last["date"],"exitPrice":round(last["close"],4),"exitReason":"end_of_data",
          "netReturnPct":round(ret,3),"stopTriggerDate":stop_trigger_date,
          "stopTriggerClose":round(stop_trigger_close,4) if stop_trigger_close is not None else None,
          "stopThresholdPct":None,"gapBeyondThresholdPp":None})
    peak=1.0; peak_date=rows[0]["date"] if rows else None
    max_dd=0.0; dd_peak_date=peak_date; dd_trough_date=peak_date; trough_nav=1.0; peak_nav=1.0
    for i,v in enumerate(eq):
        if v>peak:
            peak=v; peak_date=rows[i]["date"]
        dd=v/peak-1 if peak else 0
        if dd<max_dd:
            max_dd=dd; dd_peak_date=peak_date; dd_trough_date=rows[i]["date"]
            peak_nav=peak; trough_nav=v
    stops=[t for t in trade_log if t["exitReason"]=="stop"]
    stats=base.calc_stats(eq,[t["netReturnPct"] for t in trade_log],len(rows))
    return {"code":code,"maxDrawdownPct":stats.get("maxDrawdownPct"),
      "drawdownPeakDate":dd_peak_date,"drawdownTroughDate":dd_trough_date,
      "drawdownPeakEquity":round(peak_nav,5),"drawdownTroughEquity":round(trough_nav,5),
      "totalReturnPct":stats.get("totalReturnPct"),"annualizedReturnPct":stats.get("annualizedReturnPct"),
      "sharpe":stats.get("sharpe"),"trades":len(trade_log),"stopTriggers":stop_triggers,
      "stopExecutions":len(stops),"stopExitReturnsPct":[t["netReturnPct"] for t in stops],
      "worstStopExitPct":min([t["netReturnPct"] for t in stops],default=None),
      "stopExitsWorseThanMinus7Pct":sum(t["netReturnPct"] < -7 for t in stops),
      "blockedLimitDown":blocked_down,"missingOpen":missing_open,"tradeLog":trade_log}

def main():
    raw_text=SRC.read_text(encoding="utf-8")
    if raw_text.endswith("\\n"): raw_text=raw_text[:-2]
    raw=json.loads(raw_text)
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    filt=base.V20_FILTERS[study.V20_NAME]
    results=[]
    limited_history=[]
    excluded_data=[]
    for item in items:
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if len(bars)<260:
            limited_history.append({"code":str(item.get("code")),"name":item.get("name"),
              "historyBars":len(bars),"historyStart":bars[0].get("date") if bars else None,
              "historyEnd":bars[-1].get("date") if bars else None,
              "reason":"上市历史不足260根；保留可用行情数据，但不纳入260根长样本策略审计"})
            continue
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or not bars:
            excluded_data.append({"code":str(item.get("code")),"name":item.get("name"),
              "historyBars":len(bars),"reason":"非前复权、数据降级标记或无历史数据"})
            continue
        rows,_,_=study.build_rows(bars)
        results.append(audit_one(rows,str(item["code"]),filt,0.07))
    eligible=len(results)
    dd=sorted([x["maxDrawdownPct"] for x in results if x["maxDrawdownPct"] is not None])
    med=lambda k: round(statistics.median([x[k] for x in results if x[k] is not None]),3) if any(x[k] is not None for x in results) else None
    stops=[t for x in results for t in x["tradeLog"] if t["exitReason"]=="stop"]
    report={"version":"selected-88-stoploss-audit.1.2","dataAsOf":raw.get("asOf"),
      "method":"Exact replay of the published V20 + fixed 7% close-confirmed, next-open stop rules and normal costs; per-stock all-in simulator.",
      "requestedStocks":len(items),"dataCoverage":{"allPoolStocksPresent":len(items)==len([x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]),
        "longHistoryEligible":eligible,"limitedHistoryStocks":len(limited_history),
        "excludedDataStocks":len(excluded_data),"limitedHistory":limited_history,
        "excludedData":excluded_data},
      "eligibleStocks":eligible,"medianMaxDrawdownPct":med("maxDrawdownPct"),
      "medianTotalReturnPct":med("totalReturnPct"),"totalStopExecutions":len(stops),
      "stopExitReturnMedianPct":round(statistics.median([t["netReturnPct"] for t in stops]),3) if stops else None,
      "stopExitWorseThanMinus7Pct":sum(t["netReturnPct"] < -7 for t in stops),
      "worstStopExitPct":min([t["netReturnPct"] for t in stops],default=None),
      "worstDrawdowns":sorted(results,key=lambda x:x["maxDrawdownPct"] if x["maxDrawdownPct"] is not None else 0)[:20],
      "stocks":results,"status":"DIAGNOSTIC_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k not in ("stocks","worstDrawdowns")},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
