#!/usr/bin/env python3
"""Test combined initial hard stop + peak-close trailing stop on selected 91 stocks."""
import json,statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"selected-91-stock-combined-stops.json"
FILT=base.V20_FILTERS["V20_R01_T01_W01_S0.40"]

def simulate(rows,code,initial_pct,trailing_pct):
    buys,sells=base.build_trade_signals(rows)
    limit=.195 if str(code).startswith(("300","688")) else .095
    cash=1.; shares=0.; active=None; peak=None; pending=False; eq=[]; trades=[]
    exits=triggers=blocked=0
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open") or 0)
        except (TypeError,ValueError): op=0
        prev=rows[i-1]["close"] if i else None
        if active and (pending or day in sells):
            if op>0 and prev is not None:
                lower=prev*(1-limit)
                hi=float(row["bar"].get("high") or row["close"])
                lo=float(row["bar"].get("low") or row["close"])
                locked=op<=lower*1.001 and hi<=lower*1.001 and lo>=lower*.999
                if locked: blocked+=1; pending=True
                else:
                    proceeds=shares*op*(1-base.SELL_COST)
                    trades.append((proceeds/active["capital"]-1)*100)
                    cash+=proceeds; shares=0; active=None; sold=True; pending=False; peak=None
        if not active and not sold:
            cand=buys.get(day,[])
            if cand and FILT(cand[0]) and op>0 and prev is not None:
                upper=prev*(1+limit)
                hi=float(row["bar"].get("high") or row["close"])
                lo=float(row["bar"].get("low") or row["close"])
                locked=op>=upper*.999 and lo>=upper*.999 and hi<=upper*1.001
                if not locked:
                    capital=cash; shares=cash/(op*(1+base.BUY_COST)); cash=0
                    active={"capital":capital,"entry":op}; peak=op
        if active:
            lo=float(row["bar"].get("low") or row["close"])
            level=max(active["entry"]*(1-initial_pct),(peak or active["entry"])*(1-trailing_pct))
            if lo<=level:
                triggers+=1
                if op>0 and prev is not None:
                    lower=prev*(1-limit)
                    hi=float(row["bar"].get("high") or row["close"])
                    daylo=float(row["bar"].get("low") or row["close"])
                    locked=op<=lower*1.001 and hi<=lower*1.001 and daylo>=lower*.999
                    if locked: blocked+=1; pending=True
                    else:
                        fill=op if op<=level else level
                        proceeds=shares*fill*(1-base.SELL_COST)
                        trades.append((proceeds/active["capital"]-1)*100)
                        cash+=proceeds; shares=0; active=None; sold=True; exits+=1; pending=False; peak=None
            if active: peak=max(peak or active["entry"],row["close"])
        eq.append(cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0))
    if active and rows:
        proceeds=shares*rows[-1]["close"]*(1-base.SELL_COST)
        trades.append((proceeds/active["capital"]-1)*100)
    out=base.calc_stats(eq,trades,len(rows))
    out.update({"stopTriggers":triggers,"stopExecutions":exits,"blockedLimitDown":blocked})
    return out

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8").removesuffix("\\n"))
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    cached=[]
    for item in items:
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260: continue
        rows,_,_=study.build_rows(bars)
        cached.append((str(item["code"]),rows))
    # Focused local grid around prior leaders: 30 combinations.
    variants=[(i,t) for i in (.03,.0325,.035,.0375,.04,.0425,.045) for t in (.0625,.065,.0675,.07,.0725)]
    result=[]
    for initial,trailing in variants:
        records=[simulate(rows,code,initial,trailing) for code,rows in cached]
        x={"initialStopPct":initial*100,"trailingStopPct":trailing*100,"stocksTested":len(records),
          "positiveStocks":sum(v["totalReturnPct"]>0 for v in records),
          "totalTrades":sum(v["trades"] for v in records),
          "stopExecutions":sum(v["stopExecutions"] for v in records)}
        for k in ("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct"):
            vals=[v[k] for v in records if v.get(k) is not None]
            x["median"+k[0].upper()+k[1:]]=round(statistics.median(vals),3 if k=="sharpe" else 2) if vals else None
        result.append(x)
    ranked=sorted(result,key=lambda x:(x.get("medianSharpe") if x.get("medianSharpe") is not None else -999,x.get("medianMaxDrawdownPct") if x.get("medianMaxDrawdownPct") is not None else -999),reverse=True)
    report={"version":"selected-91-stock-combined-stops.3.0","dataAsOf":raw.get("asOf"),
      "universe":{"requested":len(items),"eligible":len(cached),"excluded":len(items)-len(cached)},
      "method":"Same V20 MA10x2 entries and normal costs. Combined protective level is the tighter of entry-anchored initial hard stop and peak-close trailing stop; OHLC intraday execution approximation; per-stock median statistics.",
      "results":result,"ranking":ranked,"status":"RESEARCH_ONLY","grid":{"initialStopPct":[3,3.25,3.5,3.75,4,4.25,4.5],"trailingStopPct":[6.25,6.5,6.75,7,7.25],"combinations":35}}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"universe":report["universe"],"ranking":ranked},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
