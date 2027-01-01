#!/usr/bin/env python3
"""Walk-forward validation for the dual-confirmed MA10 trigger.

MA10 is the only entry/exit trigger. RSI bands are entry filters only.
Signals are confirmed on completed daily bars and filled at the next stock
session open. No same-close fills or future data are used.
"""
import datetime as dt, json, math, statistics
from pathlib import Path
import research_indicator_regimes as ind
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"ma10-walkforward-research.json"
BUY_FEE,SELL_FEE,SLIP=0.00125,0.00175,0.001
SLOTS=4
FILTERS={
 "MA10基准": lambda x: True,
 "RSI45-70": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70,
 "RSI50-70": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=70,
 "RSI45-65": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=65,
 "RSI50-65": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=65,
 "RSI40-70": lambda x: x["rsi"] is not None and 40<=x["rsi"]<=70,
 "RSI>=50": lambda x: x["rsi"] is not None and x["rsi"]>=50,
 "RSI>=55": lambda x: x["rsi"] is not None and x["rsi"]>=55,
 "RSI35-70": lambda x: x["rsi"] is not None and 35<=x["rsi"]<=70,
 "MA10非熊市": lambda x: True,
 "RSI45-70非熊市": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70,
 "RSI50-65非熊市": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=65,
 "MA10仅牛市": lambda x: True,
 "RSI45-70仅牛市": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70,
 "MA10牛市震荡": lambda x: True,
 "RSI40-60": lambda x: x["rsi"] is not None and 40<=x["rsi"]<=60,
 "RSI45-60": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=60,
 "RSI50-60": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=60,
 "RSI40-65": lambda x: x["rsi"] is not None and 40<=x["rsi"]<=65,
 "RSI35-60": lambda x: x["rsi"] is not None and 35<=x["rsi"]<=60,
 "RSI45-60非熊市": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=60,
 "RSI50-60非熊市": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=60,
 "RSI40-65非熊市": lambda x: x["rsi"] is not None and 40<=x["rsi"]<=65,
 "RSI45-65非熊市": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=65,
 "RSI45-70+量比1.2-3": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=3,
 "RSI45-70+换手1.2-3": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=3,
 "RSI50-65+量比1.2-3": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=65 and x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=3,
 "RSI50-65+换手1.2-3": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=65 and x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=3,
 "RSI45-70+MACD正": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["macd_hist"] is not None and x["macd_hist"]>0,
 "RSI45-70+KDJ多头": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["k"] is not None and x["d"] is not None and x["k"]>x["d"],
}
REGIME_FILTERS={
 "MA10非熊市": lambda g:g in ("bull","sideways"),
 "RSI45-70非熊市": lambda g:g in ("bull","sideways"),
 "RSI50-65非熊市": lambda g:g in ("bull","sideways"),
 "MA10仅牛市": lambda g:g=="bull",
 "RSI45-70仅牛市": lambda g:g=="bull",
 "MA10牛市震荡": lambda g:g in ("bull","sideways"),
 "RSI45-60非熊市": lambda g:g in ("bull","sideways"),
 "RSI50-60非熊市": lambda g:g in ("bull","sideways"),
 "RSI40-65非熊市": lambda g:g in ("bull","sideways"),
 "RSI45-65非熊市": lambda g:g in ("bull","sideways"),
}
def stats(eq,trades,dates,regimes):
 if not eq:return {"trades":0}
 rets=[];p=1.
 for x in eq: rets.append(x/p-1 if p else 0);p=x
 n=len(rets); years=max(n/252,1/252)
 cagr=((eq[-1]**(1/years))-1)*100 if eq[-1]>0 else -100
 peak=1.;dd=0.
 for x in eq: peak=max(peak,x);dd=min(dd,x/peak-1)
 vol=statistics.pstdev(rets)*math.sqrt(252) if n>1 else 0
 sh=statistics.mean(rets)*252/vol if vol else None
 wins=[x["returnPct"] for x in trades if x["returnPct"]>0]
 losses=[x["returnPct"] for x in trades if x["returnPct"]<0]
 byreg={}
 for rg in ("bull","bear","sideways","unknown"):
  rr=[rets[i] for i,d in enumerate(dates) if i<len(rets) and regimes.get(d)==rg]
  byreg[rg]=round((math.prod(1+x for x in rr)-1)*100,2) if rr else None
 yearly={}
 for y in sorted({d[:4] for d in dates}):
  rr=[rets[i] for i,d in enumerate(dates) if i<len(rets) and d.startswith(y)]
  yearly[y]=round((math.prod(1+x for x in rr)-1)*100,2) if rr else None
 return {"totalReturnPct":round((eq[-1]-1)*100,2),"annualizedReturnPct":round(cagr,2),
  "maxDrawdownPct":round(dd*100,2),"sharpe":round(sh,3) if sh is not None else None,
  "trades":len(trades),"winRatePct":round(len(wins)/len(trades)*100,2) if trades else 0,
  "profitFactor":round(sum(wins)/abs(sum(losses)),3) if losses and wins else None,
  "marketRegimeReturnsPct":byreg,"calendarYearReturnsPct":yearly}
def main():
 raw=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
 items,audit=engine.prepare_stock_research_universe(raw)
 if not audit.get("passed") or len(items)<50: raise RuntimeError("Universe gate failed: "+json.dumps(audit))
 # The legacy marketVane series may stop years before the stock histories.
 expected_market_dates=sorted({engine.normalize_market_date(bar.get("date"))
  for item in items for bar in (item.get("history") or []) if bar.get("date")})
 broad_code,broad,source=engine.fetch_broad_market_index(expected_market_dates)
 regimes=ind.market_regimes(broad)
 bycode={};all_dates=set();buy_events={};sell_events={}
 for item in items:
  bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
  feat,_,_=ind.build_features(bars)
  closes=[float(b["close"]) for b in bars]
  mas=[sum(closes[i-9:i+1])/10 if i>=9 else None for i in range(len(bars))]
  rows=[]
  for i,f in enumerate(feat):
   d=f["date"];all_dates.add(d)
   rows.append({"date":d,"bar":bars[i],"close":closes[i],"ma10":mas[i],"rsi":f["rsi14"],"volume_ratio":f["volume_ratio20"],"turnover_ratio":f["turnover_ratio20"],"macd_hist":f["hist"],"k":f["k"],"d":f["d"]})
  code=str(item["code"]);bycode[code]={x["date"]:x for x in rows}
  for i in range(2,len(rows)-1):
   a,b,c,nxt=rows[i-2],rows[i-1],rows[i],rows[i+1]
   if None in (a["ma10"],b["ma10"],c["ma10"]):continue
   if a["close"]<=a["ma10"] and b["close"]>b["ma10"] and c["close"]>c["ma10"]:
    buy_events.setdefault(nxt["date"],[]).append({"code":code,"row":nxt,"rsi":c["rsi"],
      "strength":c["close"]/c["ma10"]-1 if c["ma10"] else 0,"signalDate":c["date"],
      "volume_ratio":c.get("volume_ratio"),"turnover_ratio":c.get("turnover_ratio"),
      "macd_hist":c.get("macd_hist"),"k":c.get("k"),"d":c.get("d")})
   if b["close"]<b["ma10"] and c["close"]<c["ma10"]:
    sell_events.setdefault(nxt["date"],[]).append(code)
 dates=sorted(d for d in all_dates if d in regimes)
 if len(dates)<500:raise RuntimeError("Insufficient aligned sessions: "+str(len(dates)))
 # Fixed calendar-year, non-overlapping periods. All prior bars remain
 # available for indicator warm-up; each portfolio starts flat at its boundary.
 n=len(dates)
 # Split by parsed calendar year, not lexicographic string boundaries.
 # Source dates can arrive as YYYYMMDD, YYYY-MM-DD, or non-zero-padded
 # YYYY-M-D; normalize first so validation/test windows cannot silently vanish.
 def calendar_year(value):
  text=str(value).strip()
  match=__import__("re").match(r"^(\\d{4})",text)
  if not match:
   raise ValueError("Unparseable trading date: "+repr(value))
  return int(match.group(1))
 year_counts={}
 for day in dates:
  year=calendar_year(day);year_counts[year]=year_counts.get(year,0)+1
 periods={"train":[d for d in dates if calendar_year(d)<=2024],
          "validation":[d for d in dates if calendar_year(d)==2025],
          "test":[d for d in dates if calendar_year(d)==2026]}
 if min(len(v) for v in periods.values())<60:
  raise RuntimeError("Insufficient calendar-year split coverage: "+str({
   "counts":{k:len(v) for k,v in periods.items()},"yearCounts":year_counts,
   "dateRange":[dates[0],dates[-1]],"samples":dates[:3]+dates[-3:]}))
 def run(name,period,cost_mult=1):
  ds=period;allowed=set(ds);cash=1.;positions={};eq=[];trades=[]
  fee_b=BUY_FEE*cost_mult;fee_s=SELL_FEE*cost_mult;sl=SLIP*cost_mult
  for day in ds:
   # Exit first; only the confirmed MA10 breakdown can close positions.
   for code in sell_events.get(day,[]):
    if code not in positions:continue
    row=bycode[code].get(day)
    if not row:continue
    op=float(row["bar"].get("open") or row["close"])
    prev=positions[code]
    if prev.get("prev_close") and op<=prev["prev_close"]*.905 and row["close"]<=prev["prev_close"]*.905:
     continue
    proceeds=prev["shares"]*op*(1-sl)*(1-fee_s);cash+=proceeds
    trades.append({"code":code,"entryDate":prev["entryDate"],"exitDate":day,
      "returnPct":(proceeds/prev["capital"]-1)*100})
    del positions[code]
   candidates=[x for x in buy_events.get(day,[]) if x["code"] not in positions
    and FILTERS[name](x)
    and REGIME_FILTERS.get(name,lambda g:True)(regimes.get(x["signalDate"],"unknown"))]
   candidates.sort(key=lambda x:(-x["strength"],x["code"]))
   for ev in candidates:
    if len(positions)>=SLOTS or cash<=1e-9:break
    code=ev["code"];row=ev["row"];op=float(row["bar"].get("open") or row["close"])
    prevrow=bycode[code].get(ev["signalDate"])
    prevclose=float(prevrow["close"]) if prevrow else 0
    if prevclose and op>=prevclose*1.095:continue
    capital=min(cash,1/SLOTS)
    fill=op*(1+sl);shares=capital*(1-fee_b)/fill
    cash-=capital
    positions[code]={"shares":shares,"capital":capital,"entryDate":day,"prev_close":row["close"]}
   nav=cash
   for code,p in positions.items():
    row=bycode[code].get(day)
    if row:
     p["prev_close"]=row["close"]
     nav+=p["shares"]*row["close"]*(1-sl)*(1-fee_s)
    else:nav+=p["capital"]
   eq.append(nav)
  if ds:
   last=ds[-1]
   for code,p in positions.items():
    row=bycode[code].get(last);px=row["close"] if row else 0
    proceeds=p["shares"]*px*(1-sl)*(1-fee_s)
    trades.append({"code":code,"entryDate":p["entryDate"],"exitDate":last,
      "returnPct":(proceeds/p["capital"]-1)*100,"reason":"period_end_mark"})
  return stats(eq,trades,ds,regimes)
 results={}
 for name in FILTERS:
  results[name]={}
  for period,ds in periods.items():
   results[name][period]=run(name,ds,1)
   results[name][period+"_cost2x"]=run(name,ds,2)
   results[name][period+"_cost3x"]=run(name,ds,3)
 ranked=sorted([{"filter":k,**v["train"]} for k,v in results.items()],
   key=lambda x:(x.get("sharpe") if x.get("sharpe") is not None else -999),reverse=True)
 report={"version":"ma10-walkforward-research.2","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
  "dataAsOf":raw.get("asOf"),"universe":{"stocks":len(bycode),"rawItems":len(raw.get("items") or []),
  "eligibleAudit":audit,"sessions":n,"periods":{k:{"start":v[0],"end":v[-1],"sessions":len(v)} for k,v in periods.items()}},
  "marketIndex":{"code":broad_code,"source":source},
  "method":{"trigger":"Two consecutive closes above MA10 after prior close at/below MA10 for entry; two consecutive closes below MA10 for exit. Indicators never trigger either side.",
  "execution":"Signal confirmed at close; next stock-session open execution. No same-close fill.",
  "selection":"At most four concurrent names; candidates sorted by close/MA10 breakout strength then code. Idle cash retained.",
  "costs":"1x: buy fee 0.125%, sell fee 0.175%, slippage 0.1% each side; 2x and 3x multiply all three costs.",
  "split":"Fixed calendar periods: train through 2024-12-31, validation calendar 2025, untouched test calendar 2026. Each period starts flat; prior bars are retained only for indicator warm-up.",
  "regime":"Broad-market index close/MA20/MA60 and MA20 slope, point-in-time."},
  "filters":list(FILTERS.keys()),"results":results,"trainRankingBySharpe":ranked,
  "regimeFilterPolicy":"Regime is measured on signal date using broad index point-in-time state; only filters entries, never triggers exits. Non-bear means bull or sideways; unknown is excluded for gated variants.",
  "limitations":["Current surviving-stock universe only; historical delisted/ST constituents are not reconstructed.",
  "Historical daily data does not validate same-day pre-close execution; next session open is used.",
  "Limit-up/down block is approximate; exact historical ST limits, suspensions, corporate actions and queue fills need further audit.",
  "Periods are non-overlapping, but current-stock survivorship bias remains.",
  "This is research-only; parameters must not be promoted without consistent validation and test results."],
  "status":"RESEARCH_ONLY"}
 OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
 print(json.dumps({"dataAsOf":report["dataAsOf"],"stocks":len(bycode),"sessions":n,
  "periods":report["universe"]["periods"],"trainRanking":ranked[:5],
  "validation":{k:results[k]["validation"] for k in FILTERS},
  "test":{k:results[k]["test"] for k in FILTERS}},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
