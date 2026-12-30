#!/usr/bin/env python3
"""Compare protective risk exits for stocks without changing V20 MA10-confirmed entries."""
import json,statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-stock-exit-guards.json"
BASE_FILTER=base.V20_FILTERS["V20_R01_T01_W01_S0.40"]

def market_states(bars):
    bars=sorted(bars,key=lambda x:engine.normalize_market_date(x.get("date")))
    c=[float(x["close"]) for x in bars]; out={}
    for i,b in enumerate(bars):
        m20=sum(c[i-19:i+1])/20 if i>=19 else None
        m60=sum(c[i-59:i+1])/60 if i>=59 else None
        m60prev=sum(c[i-119:i-59])/60 if i>=119 else None
        out[engine.normalize_market_date(b.get("date"))]={
          "market_bear":m20 is not None and m60 is not None and c[i]<m60 and m20<m60 and (m60prev is None or m60<m60prev)}
    return out

def simulate(rows,code,stop_pct,guard):
    buy_exec,sell_exec=base.build_trade_signals(rows)
    limit_pct=.195 if str(code).startswith(("300","688")) else .095
    cash=1.; shares=0.; active=None; eq=[]; trades=[]
    pending_exit=False; pending_stop=False; pending_guard=False; peak=None
    stop_triggers=stop_exits=guard_triggers=guard_exits=blocked=0
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open") or 0)
        except (TypeError,ValueError): op=0
        prev=rows[i-1]["close"] if i else None
        if active and (pending_exit or day in sell_exec):
            if op>0 and prev is not None:
                lower=prev*(1-limit_pct)
                hi=float(row["bar"].get("high") or row["close"])
                lo=float(row["bar"].get("low") or row["close"])
                locked=op<=lower*1.001 and hi<=lower*1.001 and lo>=lower*.999
                if locked:
                    blocked+=1; pending_exit=True
                else:
                    proceeds=shares*op*(1-base.SELL_COST)
                    trades.append((proceeds/active["entryCapital"]-1)*100)
                    cash+=proceeds; shares=0; active=None; sold=True
                    if pending_stop: stop_exits+=1
                    if pending_guard: guard_exits+=1
                    pending_exit=pending_stop=pending_guard=False; peak=None
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates and BASE_FILTER(candidates[0]) and op>0 and prev is not None:
                upper=prev*(1+limit_pct)
                hi=float(row["bar"].get("high") or row["close"])
                lo=float(row["bar"].get("low") or row["close"])
                locked=op>=upper*.999 and lo>=upper*.999 and hi<=upper*1.001
                if not locked:
                    cap=cash; shares=cash/(op*(1+base.BUY_COST)); cash=0
                    active={"entryCapital":cap,"entryPrice":op}; peak=op
        if active:
            lo=float(row["bar"].get("low") or row["close"])
            stop_level=(peak or active["entryPrice"])*(1-stop_pct)
            if lo<=stop_level and not pending_stop:
                stop_triggers+=1
                if op>0 and prev is not None:
                    lower=prev*(1-limit_pct)
                    hi=float(row["bar"].get("high") or row["close"])
                    daylo=float(row["bar"].get("low") or row["close"])
                    locked=op<=lower*1.001 and hi<=lower*1.001 and daylo>=lower*.999
                    if locked:
                        blocked+=1; pending_exit=True; pending_stop=True
                    else:
                        fill=op if op<=stop_level else stop_level
                        proceeds=shares*fill*(1-base.SELL_COST)
                        trades.append((proceeds/active["entryCapital"]-1)*100)
                        cash+=proceeds; shares=0; active=None; sold=True
                        stop_exits+=1; pending_exit=pending_stop=pending_guard=False; peak=None
            if active:
                if guard=="market_bear": hit=row.get("market_bear",False)
                elif guard=="stock_below_ma20": hit=row.get("stock_below_ma20",False)
                elif guard=="stock_below_ma60": hit=row.get("stock_below_ma60",False)
                elif guard=="market_bear_or_stock_below_ma20": hit=row.get("market_bear",False) or row.get("stock_below_ma20",False)
                elif guard=="market_bear_or_stock_below_ma60": hit=row.get("market_bear",False) or row.get("stock_below_ma60",False)
                elif guard=="market_bear_and_stock_below_ma20": hit=row.get("market_bear",False) and row.get("stock_below_ma20",False)
                else: hit=False
                if hit and not pending_exit:
                    guard_triggers+=1; pending_exit=True; pending_guard=True
                peak=max(peak or active["entryPrice"],row["close"])
        eq.append(cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0))
    if active and rows:
        proceeds=shares*rows[-1]["close"]*(1-base.SELL_COST)
        trades.append((proceeds/active["entryCapital"]-1)*100)
    out=base.calc_stats(eq,trades,len(rows))
    out.update({"stopTriggers":stop_triggers,"stopExecutions":stop_exits,
      "riskExitTriggers":guard_triggers,"riskExitExecutions":guard_exits,"blockedLimitDown":blocked})
    return out

def summarize(records):
    vals=[x["metrics"] for x in records]
    out={"stocksTested":len(vals),"positiveStocks":sum(x["totalReturnPct"]>0 for x in vals),
      "totalTrades":sum(x["trades"] for x in vals),
      "riskExitExecutions":sum(x["riskExitExecutions"] for x in vals),
      "stopExecutions":sum(x["stopExecutions"] for x in vals)}
    for k in ("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct"):
        xs=[x[k] for x in vals if x.get(k) is not None]
        out["median"+k[0].upper()+k[1:]]=round(statistics.median(xs),3 if k=="sharpe" else 2) if xs else None
    return out

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8").removesuffix("\\n"))
    mkt=market_states(raw.get("marketVane") or [])
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    cached=[]
    for item in items:
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260: continue
        rows,_,_=study.build_rows(bars)
        for row in rows:
            row.update(mkt.get(row["date"],{}))
            row["stock_below_ma20"]=row.get("ma20") is not None and row["close"]<row["ma20"] and row.get("ma20") is not None and row.get("ma60") is not None and row["ma20"]<row["ma60"]
            row["stock_below_ma60"]=row.get("ma60") is not None and row["close"]<row["ma60"]
        cached.append((str(item["code"]),item.get("name"),rows))
    guards=["none","market_bear","stock_below_ma20","stock_below_ma60",
      "market_bear_or_stock_below_ma20","market_bear_or_stock_below_ma60","market_bear_and_stock_below_ma20"]
    results={}
    for stop in (.05,.07,.08):
        for guard in guards:
            key=f"盘中移动止损{stop*100:.0f}%"+("无额外保护" if guard=="none" else "|"+guard)
            records=[{"code":code,"name":name,"metrics":simulate(rows,code,stop,guard)} for code,name,rows in cached]
            results[key]=summarize(records)
    ranked=sorted(results.items(),key=lambda kv:((kv[1].get("medianSharpe") if kv[1].get("medianSharpe") is not None else -999),(kv[1].get("medianMaxDrawdownPct") if kv[1].get("medianMaxDrawdownPct") is not None else -999)),reverse=True)
    report={"version":"selected-91-stock-exit-guards.1.0","dataAsOf":raw.get("asOf"),
      "universe":{"requested":len(items),"eligible":len(cached),"excluded":len(items)-len(cached)},
      "method":"Identical V20 dual-MA10 confirmed entries, normal costs, and same per-stock simulator. Compare intraday trailing stops plus point-in-time market/stock protective exits; normal MA10 dual-close exit remains active. OHLC stop fills are approximations; per-stock medians, not combined portfolio returns.",
      "results":results,"ranking":ranked,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"universe":report["universe"],"ranking":ranked},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
