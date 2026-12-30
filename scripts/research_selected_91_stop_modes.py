#!/usr/bin/env python3
"""Compare alternative protective-exit mechanics on the same V20 stock entry signals."""
import json, statistics
from pathlib import Path
import research_selected_91_stoploss as study
import research_selected_41_ma10 as base
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-stop-modes.json"
MODES=["no_stop","close_fixed_7","intraday_fixed_7","close_trailing_7","intraday_trailing_7",
       "atr_trailing_1_5","atr_trailing_2_0","atr_trailing_2_5","ma10_one_close"]

def simulate(rows,code,filt,mode):
    buy_exec,sell_exec=base.build_trade_signals(rows)
    limit_pct=.195 if str(code).startswith(("300","688")) else .095
    cash=1.0; shares=0.0; active=None; eq=[]; trades=[]
    pending_exit=False; pending_stop=False; pending_reason=None
    peak_close=None; stop_exits=0; stop_triggers=0; blocked_down=0
    def close_position(price,day,reason):
        nonlocal cash,shares,active,pending_exit,pending_stop,pending_reason,peak_close,stop_exits
        proceeds=shares*price*(1-base.SELL_COST)
        ret=(proceeds/active["entryCapital"]-1)*100
        trades.append({"return":ret,"reason":reason})
        cash+=proceeds; shares=0.0; active=None
        if reason.startswith("stop"): stop_exits+=1
        pending_exit=False; pending_stop=False; pending_reason=None; peak_close=None
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open"))
        except (TypeError,ValueError): op=0.0
        prev_close=rows[i-1]["close"] if i else None
        # Execute confirmed close-based exits at today's open.
        if active and (pending_exit or day in sell_exec):
            if op>0 and prev_close is not None:
                lower=prev_close*(1-limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked=(op<=lower*1.001 and high<=lower*1.001 and low>=lower*.999)
                if locked:
                    blocked_down+=1; pending_exit=True
                    if pending_reason is None: pending_reason="ma10"
                else:
                    reason=pending_reason or "ma10"
                    close_position(op,day,reason); sold=True
        # Enter at next-session open using unchanged V20 confirmed-MA10 signals.
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates and filt(candidates[0]) and op>0 and prev_close is not None:
                upper=prev_close*(1+limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked=(op>=upper*.999 and low>=upper*.999 and high<=upper*1.001)
                if not locked:
                    entry_capital=cash
                    shares=cash/(op*(1+base.BUY_COST)); cash=0.0
                    active={"entryCapital":entry_capital,"entryPrice":op,"entryDate":day}
                    peak_close=op
        # Intraday stop modes use only information available at the start of the session
        # (prior peak close / prior ATR); stop price is used unless the session gaps below it.
        if active and mode in ("intraday_fixed_7","intraday_trailing_7","atr_trailing_1_5","atr_trailing_2_0","atr_trailing_2_5"):
            low=float(row["bar"].get("low") or row["close"])
            stop_level=None
            if mode=="intraday_fixed_7":
                stop_level=active["entryPrice"]*.93
            elif mode=="intraday_trailing_7":
                stop_level=(peak_close or active["entryPrice"])*.93
            else:
                mult=float(mode.removeprefix("atr_trailing_").replace("_","."))
                if i>0:
                    prev=rows[i-1]
                    atr=(prev.get("atr_pct") or 0)*prev["close"]/100
                    if atr>0: stop_level=(peak_close or active["entryPrice"])-mult*atr
            if stop_level is not None and low<=stop_level and not pending_stop:
                stop_triggers+=1
                if op>0 and prev_close is not None:
                    lower=prev_close*(1-limit_pct)
                    high=float(row["bar"].get("high") or row["close"])
                    day_low=float(row["bar"].get("low") or row["close"])
                    locked=(op<=lower*1.001 and high<=lower*1.001 and day_low>=lower*.999)
                    if locked:
                        blocked_down+=1; pending_exit=True; pending_stop=True; pending_reason="stop_intraday"
                    else:
                        fill=op if op<=stop_level else stop_level
                        close_position(fill,day,"stop_intraday"); sold=True
        # Close-confirmed fixed/trailing/ATR and one-close MA10 exits are queued for next open.
        if active:
            trigger=False; reason=None
            if mode=="close_fixed_7" and row["close"]<=active["entryPrice"]*.93:
                trigger=True; reason="stop_close_fixed"
            elif mode=="close_trailing_7" and peak_close is not None and row["close"]<=peak_close*.93:
                trigger=True; reason="stop_close_trailing"
            elif mode in ("atr_trailing_1_5","atr_trailing_2_0","atr_trailing_2_5") and i>0:
                mult=float(mode.split("_")[-1].replace("_","."))
                prev=rows[i-1]; atr=(row.get("atr_pct") or 0)*row["close"]/100
                level=(peak_close or active["entryPrice"])-mult*atr
                if row["close"]<=level:
                    trigger=True; reason="stop_close_atr"
            elif mode=="ma10_one_close" and row.get("ma10") is not None and row["close"]<row["ma10"]:
                trigger=True; reason="ma10_one_close"
            if trigger and not pending_stop:
                stop_triggers+=1; pending_exit=True; pending_stop=reason.startswith("stop")
                pending_reason=reason
            peak_close=max(peak_close or active["entryPrice"],row["close"])
        nav=cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0.0)
        eq.append(nav)
    if active and rows:
        proceeds=shares*rows[-1]["close"]*(1-base.SELL_COST)
        trades.append({"return":(proceeds/active["entryCapital"]-1)*100,"reason":"end"})
    stats=base.calc_stats(eq,[x["return"] for x in trades],len(rows))
    stats.update({"stopLossExecutions":stop_exits,"stopTriggers":stop_triggers,
      "blockedLimitDown":blocked_down,"stopExitMedianPct":round(statistics.median([x["return"] for x in trades if x["reason"].startswith("stop")]),2) if any(x["reason"].startswith("stop") for x in trades) else None})
    return stats

def summarize(rows):
    valid=[x for x in rows if x["status"]=="ELIGIBLE"]
    keys=["totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct","stopExitMedianPct"]
    out={"stocksTested":len(valid),"positiveStocks":sum(x["metrics"]["totalReturnPct"]>0 for x in valid),
         "totalTrades":sum(x["metrics"].get("trades",0) for x in valid),
         "stopLossExecutions":sum(x["metrics"].get("stopLossExecutions",0) for x in valid),
         "stopTriggers":sum(x["metrics"].get("stopTriggers",0) for x in valid)}
    for key in keys:
        vals=[x["metrics"].get(key) for x in valid if x["metrics"].get(key) is not None]
        out["median"+key[0].upper()+key[1:]]=round(statistics.median(vals),3 if key=="sharpe" else 2) if vals else None
    return out

def main():
    raw_text=SRC.read_text(encoding="utf-8")
    if raw_text.endswith("\\n"): raw_text=raw_text[:-2]
    raw=json.loads(raw_text)
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    filt=base.V20_FILTERS[study.V20_NAME]
    results={m:[] for m in MODES}; audit=[]
    for item in items:
        code=str(item["code"]); bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        reasons=[]
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260: continue
        rows,_,_=study.build_rows(bars)
        for mode in MODES:
            results[mode].append({"code":code,"name":item.get("name"),"status":"ELIGIBLE",
                                  "metrics":simulate(rows,code,filt,mode)})
    summary={m:summarize(v) for m,v in results.items()}
    ranked=sorted([{"mode":m,**summary[m]} for m in MODES],
      key=lambda x:(x.get("medianSharpe") or -999,x.get("medianMaxDrawdownPct") or -999),reverse=True)
    report={"version":"selected-91-stop-modes.1.0","dataAsOf":raw.get("asOf"),
      "universe":{"requested":len(items),"eligible":len(results["no_stop"])},
      "method":"Same V20 MA10-confirmed entries, same normal transaction costs, separate exit-mode comparison. Intraday stop assumes threshold fill unless open gaps below threshold; OHLC approximation.",
      "modes":summary,"rankingBySharpe":ranked,"stocksByMode":results,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"universe":report["universe"],"modes":summary,"rankingBySharpe":ranked},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
