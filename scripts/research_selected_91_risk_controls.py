#!/usr/bin/env python3
"""Research stock risk controls: market regime, stock trend, volatility caps and trailing-stop refinement."""
import json, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_selected_91_stop_modes as modes
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-risk-controls.json"
BASE_FILTER=base.V20_FILTERS["V20_R01_T01_W01_S0.40"]

def market_states(bars):
    bars=sorted(bars,key=lambda x:engine.normalize_market_date(x.get("date")))
    c=[float(x["close"]) for x in bars]
    out={}
    for i,b in enumerate(bars):
        ma20=sum(c[i-19:i+1])/20 if i>=19 else None
        ma60=sum(c[i-59:i+1])/60 if i>=59 else None
        ma20prev=sum(c[i-39:i-19])/20 if i>=39 else None
        out[engine.normalize_market_date(b.get("date"))]={
          "market_above_ma60":ma60 is not None and c[i]>ma60,
          "market_bull":ma20 is not None and ma60 is not None and c[i]>ma60 and ma20>ma60 and (ma20prev is None or ma20>ma20prev)
        }
    return out

def simulate(rows,code,filt,stop_pct):
    buy_exec,sell_exec=base.build_trade_signals(rows)
    limit_pct=.195 if str(code).startswith(("300","688")) else .095
    cash=1.0; shares=0.0; active=None; eq=[]; trades=[]
    pending_exit=False; pending_stop=False; peak_close=None
    stop_exits=stop_triggers=blocked_down=0
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open") or 0)
        except (TypeError,ValueError): op=0
        prev_close=rows[i-1]["close"] if i else None
        if active and (pending_exit or day in sell_exec):
            if op>0 and prev_close is not None:
                lower=prev_close*(1-limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked=op<=lower*1.001 and high<=lower*1.001 and low>=lower*.999
                if locked:
                    blocked_down+=1; pending_exit=True
                else:
                    proceeds=shares*op*(1-base.SELL_COST)
                    trades.append((proceeds/active["entryCapital"]-1)*100)
                    cash+=proceeds; shares=0; active=None; sold=True
                    if pending_stop: stop_exits+=1
                    pending_exit=False; pending_stop=False; peak_close=None
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates and filt(candidates[0]) and op>0 and prev_close is not None:
                upper=prev_close*(1+limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked=op>=upper*.999 and low>=upper*.999 and high<=upper*1.001
                if not locked:
                    cap=cash; shares=cash/(op*(1+base.BUY_COST)); cash=0
                    active={"entryCapital":cap,"entryPrice":op}
                    peak_close=op
        if active:
            low=float(row["bar"].get("low") or row["close"])
            level=(peak_close or active["entryPrice"])*(1-stop_pct)
            if low<=level and not pending_stop:
                stop_triggers+=1
                if op>0 and prev_close is not None:
                    lower=prev_close*(1-limit_pct)
                    high=float(row["bar"].get("high") or row["close"])
                    day_low=float(row["bar"].get("low") or row["close"])
                    locked=op<=lower*1.001 and high<=lower*1.001 and day_low>=lower*.999
                    if locked:
                        blocked_down+=1; pending_exit=True; pending_stop=True
                    else:
                        fill=op if op<=level else level
                        proceeds=shares*fill*(1-base.SELL_COST)
                        trades.append((proceeds/active["entryCapital"]-1)*100)
                        cash+=proceeds; shares=0; active=None; sold=True
                        stop_exits+=1; pending_exit=False; pending_stop=False; peak_close=None
            if active:
                peak_close=max(peak_close or active["entryPrice"],row["close"])
        nav=cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0)
        eq.append(nav)
    if active and rows:
        proceeds=shares*rows[-1]["close"]*(1-base.SELL_COST)
        trades.append((proceeds/active["entryCapital"]-1)*100)
    out=base.calc_stats(eq,trades,len(rows))
    out.update({"stopLossExecutions":stop_exits,"stopTriggers":stop_triggers,"blockedLimitDown":blocked_down})
    return out

def summary(rows):
    vals=[x["metrics"] for x in rows]
    out={"stocksTested":len(vals),"positiveStocks":sum(x["totalReturnPct"]>0 for x in vals),
      "totalTrades":sum(x["trades"] for x in vals),"stopLossExecutions":sum(x["stopLossExecutions"] for x in vals)}
    for key in ("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct"):
        v=[x[key] for x in vals if x.get(key) is not None]
        out["median"+key[0].upper()+key[1:]]=round(statistics.median(v),3 if key=="sharpe" else 2) if v else None
    return out

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8").removesuffix("\\n"))
    market=market_states(raw.get("marketVane") or [])
    configs={
      "V20原筛选":lambda x:BASE_FILTER(x),
      "V20+个股趋势(MA20>MA60且收盘>MA20)":lambda x:BASE_FILTER(x) and x.get("trend_bull",False),
      "V20+波动率<=8%":lambda x:BASE_FILTER(x) and x.get("volatility") is not None and x["volatility"]<=8,
      "V20+波动率<=6%":lambda x:BASE_FILTER(x) and x.get("volatility") is not None and x["volatility"]<=6,
      "V20+波动率<=5%":lambda x:BASE_FILTER(x) and x.get("volatility") is not None and x["volatility"]<=5,
      "V20+588110站上MA60":lambda x:BASE_FILTER(x) and x.get("market_above_ma60",False),
      "V20+588110牛市状态":lambda x:BASE_FILTER(x) and x.get("market_bull",False),
      "V20+个股趋势+588110牛市":lambda x:BASE_FILTER(x) and x.get("trend_bull",False) and x.get("market_bull",False),
      "V20+波动率<=6%+588110牛市":lambda x:BASE_FILTER(x) and x.get("volatility") is not None and x["volatility"]<=6 and x.get("market_bull",False),
      "V20+个股趋势+波动率<=6%+588110牛市":lambda x:BASE_FILTER(x) and x.get("trend_bull",False) and x.get("volatility") is not None and x["volatility"]<=6 and x.get("market_bull",False)
    }
    # Use the 7% intraday trailing-stop baseline to isolate entry risk filters.
    rows_by_config={k:[] for k in configs}
    stock_items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    audit=[]
    for item in stock_items:
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260: continue
        rows,_,_=study.build_rows(bars)
        for row in rows:
            row.update(market.get(row["date"],{}))
        code=str(item["code"])
        for label,filt in configs.items():
            rows_by_config[label].append({"code":code,"name":item.get("name"),"metrics":simulate(rows,code,filt,.07)})
        audit.append(code)
    base_results={k:summary(v) for k,v in rows_by_config.items()}
    # Refine trailing-stop width on the four best risk-filter branches plus baseline.
    ranked_filters=sorted(base_results,key=lambda k:(base_results[k].get("medianSharpe") if base_results[k].get("medianSharpe") is not None else -999,base_results[k].get("medianMaxDrawdownPct") if base_results[k].get("medianMaxDrawdownPct") is not None else -999),reverse=True)
    selected=list(dict.fromkeys(["V20原筛选"]+ranked_filters[:4]))
    refined={}
    for label in selected:
        filt=configs[label]
        for stop in (.05,.06,.07,.08):
            key=f"{label}|盘中移动止损{stop*100:.0f}%"
            records=[]
            for item in stock_items:
                bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
                if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260: continue
                rows,_,_=study.build_rows(bars)
                for row in rows: row.update(market.get(row["date"],{}))
                records.append({"code":str(item["code"]),"name":item.get("name"),"metrics":simulate(rows,str(item["code"]),filt,stop)})
            refined[key]=summary(records)
    report={"version":"selected-91-risk-controls.1.0","dataAsOf":raw.get("asOf"),
      "universe":{"requested":len(stock_items),"eligible":len(audit),"excluded":len(stock_items)-len(audit)},
      "method":"Same V20 dual-MA10 confirmed entry and normal transaction costs. Compare point-in-time stock trend/volatility and 588110 regime entry gates; then refine intraday trailing stop width. Intraday OHLC execution approximation; per-stock medians, not portfolio returns.",
      "entryFilterComparisons":base_results,"stopRefinement":refined,"filterRanking":ranked_filters,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"universe":report["universe"],"entryFilterComparisons":base_results,"stopRefinement":refined,"filterRanking":ranked_filters},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
