#!/usr/bin/env python3
"""Full-history MA10 auxiliary-filter comparison; iteration 11 refresh: extend benchmark calendar and improve annualized-return search. No cost stress or OOS split.
MA10 double-close confirmation is the sole entry/exit trigger. Filters only gate entries.
"""
import datetime as dt, json, math, statistics
from pathlib import Path
import research_indicator_regimes as ind
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"ma10-auxiliary-factor-research.json"
SLOTS=4
# A-share normal-cost model: assumed broker commission 0.025% each side,
# transfer fee 0.001% each side, stamp duty 0.05% sell-side, slippage 0.10% each side.
# Minimum RMB 5 commission is not modeled because this engine uses normalized capital units.
COMMISSION=0.00025
TRANSFER_FEE=0.00001
STAMP_DUTY_SELL=0.0005
SLIPPAGE=0.001
BUY_COST_RATE=COMMISSION+TRANSFER_FEE+SLIPPAGE
SELL_COST_RATE=COMMISSION+TRANSFER_FEE+STAMP_DUTY_SELL+SLIPPAGE

FILTERS={
 "MA10基准": lambda x: True,
 "RSI低位<=30": lambda x: x["rsi"] is not None and x["rsi"]<=30,
 "RSI30-45": lambda x: x["rsi"] is not None and 30<=x["rsi"]<=45,
 "RSI40-60": lambda x: x["rsi"] is not None and 40<=x["rsi"]<=60,
 "RSI45-70": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70,
 "RSI50-70": lambda x: x["rsi"] is not None and 50<=x["rsi"]<=70,
 "KDJ多头": lambda x: x["k"] is not None and x["d"] is not None and x["k"]>x["d"],
 "KDJ金叉": lambda x: x["kdj_cross"],
 "KDJ低位多头": lambda x: x["k"] is not None and x["d"] is not None and x["k"]>x["d"] and x["k"]<50,
 "MACD柱为正": lambda x: x["macd"] is not None and x["macd"]>0,
 "MACD柱改善": lambda x: x["macd_rising"],
 "MACD金叉": lambda x: x["macd_cross"],
 "成交量比>=1.2": lambda x: x["volume_ratio"] is not None and x["volume_ratio"]>=1.2,
 "成交量比1.2-3": lambda x: x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=3,
 "成交量比>=1.5": lambda x: x["volume_ratio"] is not None and x["volume_ratio"]>=1.5,
 "换手率比>=1.2": lambda x: x["turnover_ratio"] is not None and x["turnover_ratio"]>=1.2,
 "换手率比1.2-3": lambda x: x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=3,
 "换手率比>=1.5": lambda x: x["turnover_ratio"] is not None and x["turnover_ratio"]>=1.5,
 "筹码获利比例>=50%": lambda x: x["chip_profit"] is not None and x["chip_profit"]>=50,
 "筹码获利比例30-70%": lambda x: x["chip_profit"] is not None and 30<=x["chip_profit"]<=70,
 "筹码集中度较高": lambda x: x["chip_concentration"] is not None and x["chip_concentration"]<=0.12,
 "RSI45-70+量比1.2-3": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=3,
 "RSI45-70+换手1.2-3": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=3,
 "RSI45-70+MACD正": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["macd"] is not None and x["macd"]>0,
 "RSI45-70+KDJ多头": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["k"] is not None and x["d"] is not None and x["k"]>x["d"],
 "RSI45-70+筹码获利30-70": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["chip_profit"] is not None and 30<=x["chip_profit"]<=70,
 "量比1.2-3+换手1.2-3": lambda x: x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=3 and x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=3,
 "RSI45-70+量比+换手": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=3 and x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=3,
}


# Fine-grained threshold grid: indicators remain entry filters only.
for lo,hi in [(40,65),(45,65),(50,65),(45,75),(50,75)]:
    FILTERS[f"RSI{lo}-{hi}"] = lambda x,lo=lo,hi=hi: x["rsi"] is not None and lo<=x["rsi"]<=hi
for lo,hi in [(1.0,2.0),(1.2,2.0),(1.5,2.5),(1.0,3.0),(1.2,2.5)]:
    FILTERS[f"量比{lo:g}-{hi:g}"] = lambda x,lo=lo,hi=hi: x["volume_ratio"] is not None and lo<=x["volume_ratio"]<=hi
    FILTERS[f"换手比{lo:g}-{hi:g}"] = lambda x,lo=lo,hi=hi: x["turnover_ratio"] is not None and lo<=x["turnover_ratio"]<=hi
    for rlo,rhi in [(40,65),(45,65),(50,65),(45,75)]:
        FILTERS[f"RSI{rlo}-{rhi}+量比{lo:g}-{hi:g}"] = lambda x,lo=lo,hi=hi,rlo=rlo,rhi=rhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and lo<=x["volume_ratio"]<=hi
        FILTERS[f"RSI{rlo}-{rhi}+换手比{lo:g}-{hi:g}"] = lambda x,lo=lo,hi=hi,rlo=rlo,rhi=rhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["turnover_ratio"] is not None and lo<=x["turnover_ratio"]<=hi
    for rlo,rhi in [(40,65),(45,65),(50,65),(45,75)]:
        FILTERS[f"MACD金叉+RSI{rlo}-{rhi}+量比{lo:g}-{hi:g}"] = lambda x,lo=lo,hi=hi,rlo=rlo,rhi=rhi: x["macd_cross"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and lo<=x["volume_ratio"]<=hi


# Second refinement: test narrower momentum/participation bands and independent intersections.
for rlo,rhi in [(35,60),(40,70),(45,60),(45,65),(50,70),(55,75)]:
    FILTERS[f"RSI{rlo}-{rhi}"] = lambda x,rlo=rlo,rhi=rhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi
for vlo,vhi in [(0.8,1.5),(1.0,1.8),(1.1,1.8),(1.2,1.8),(1.2,2.2),(1.3,2.0),(1.5,2.2),(1.0,2.5)]:
    FILTERS[f"量比{vlo:g}-{vhi:g}"] = lambda x,vlo=vlo,vhi=vhi: x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
    FILTERS[f"换手比{vlo:g}-{vhi:g}"] = lambda x,vlo=vlo,vhi=vhi: x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
    for rlo,rhi in [(40,65),(45,65),(50,70)]:
        FILTERS[f"RSI{rlo}-{rhi}+量比{vlo:g}-{vhi:g}+MACD金叉"] = lambda x,vlo=vlo,vhi=vhi,rlo=rlo,rhi=rhi: x["macd_cross"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
        FILTERS[f"RSI{rlo}-{rhi}+换手比{vlo:g}-{vhi:g}+MACD金叉"] = lambda x,vlo=vlo,vhi=vhi,rlo=rlo,rhi=rhi: x["macd_cross"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
        FILTERS[f"RSI{rlo}-{rhi}+量比{vlo:g}-{vhi:g}+换手比{vlo:g}-{vhi:g}"] = lambda x,vlo=vlo,vhi=vhi,rlo=rlo,rhi=rhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
    FILTERS[f"MACD金叉+量比{vlo:g}-{vhi:g}"] = lambda x,vlo=vlo,vhi=vhi: x["macd_cross"] and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
    FILTERS[f"MACD柱改善+量比{vlo:g}-{vhi:g}"] = lambda x,vlo=vlo,vhi=vhi: x["macd_rising"] and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi


# Local refinement around the strongest RSI/participation bands from the previous pass.
for rlo,rhi in [(42,65),(43,65),(45,62),(45,68),(47,65),(45,70)]:
  for vlo,vhi in [(1.1,1.7),(1.1,1.8),(1.2,1.7),(1.2,1.8),(1.25,1.75),(1.25,1.8),(1.3,1.8)]:
    FILTERS[f"RSI{rlo}-{rhi}+量比{vlo:g}-{vhi:g}"] = lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
    FILTERS[f"RSI{rlo}-{rhi}+换手比{vlo:g}-{vhi:g}"] = lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
    FILTERS[f"RSI{rlo}-{rhi}+量比及换手比{vlo:g}-{vhi:g}"] = lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
    FILTERS[f"RSI{rlo}-{rhi}+量比{vlo:g}-{vhi:g}+MACD柱改善"] = lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["macd_rising"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi

# Fourth refinement: dense local RSI/volume/turnover search, with each
# participation proxy tested independently and jointly. Filters never trigger exits.
for rlo,rhi in [(42,65),(44,65),(45,62),(45,65),(45,68),(46,66),(47,65),(48,66),(50,68)]:
  for vlo,vhi in [(1.05,1.6),(1.1,1.7),(1.15,1.75),(1.2,1.7),(1.2,1.8),(1.25,1.75),(1.3,1.8),(1.3,2.0)]:
    base=f"RSI{rlo}-{rhi}"
    FILTERS[f"{base}+量比{vlo:g}-{vhi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
    FILTERS[f"{base}+换手比{vlo:g}-{vhi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
    FILTERS[f"{base}+量比及换手比{vlo:g}-{vhi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi


# Fifth refinement around the best cost-adjusted RSI48-66 candidate.
for rlo,rhi in [(46,66),(47,66),(48,64),(48,65),(48,66),(48,67),(49,66),(50,66),(50,68),(47,67)]:
  for vlo,vhi in [(1.1,1.8),(1.15,1.8),(1.15,1.85),(1.2,1.75),(1.2,1.8),(1.2,1.85),(1.25,1.8),(1.3,1.8)]:
    p=f"RSI{rlo}-{rhi}"
    for suffix,field in [("量比","volume_ratio"),("换手比","turnover_ratio")]:
      FILTERS[f"{p}+{suffix}{vlo:g}-{vhi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,field=field: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x[field] is not None and vlo<=x[field]<=vhi
    FILTERS[f"{p}+量比及换手比{vlo:g}-{vhi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi
    FILTERS[f"{p}+量比{vlo:g}-{vhi:g}+MACD柱改善"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["macd_rising"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
    FILTERS[f"{p}+量比及换手比{vlo:g}-{vhi:g}+MACD柱改善"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["macd_rising"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and x["turnover_ratio"] is not None and vlo<=x["turnover_ratio"]<=vhi


# Sixth refinement: independently vary the lower/upper bands of volume and turnover.
# This tests whether either proxy contributes information beyond their near-duplicate values.
for rlo,rhi in [(47,67),(48,65),(48,66),(48,67)]:
  for vlo,vhi in [(1.1,1.7),(1.15,1.8),(1.2,1.8),(1.25,1.85),(1.3,1.8)]:
    p=f"RSI{rlo}-{rhi}"
    FILTERS[f"{p}+量比{vlo:g}-{vhi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
    FILTERS[f"{p}+量比{vlo:g}-{vhi:g}+MACD柱改善"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi: x["macd_rising"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi
  for tlo,thi in [(1.1,1.8),(1.15,1.8),(1.2,1.75),(1.2,1.8),(1.25,1.8)]:
    FILTERS[f"{p}+换手比{tlo:g}-{thi:g}"]=lambda x,rlo=rlo,rhi=rhi,tlo=tlo,thi=thi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["turnover_ratio"] is not None and tlo<=x["turnover_ratio"]<=thi
    for vlo,vhi in [(1.1,1.7),(1.15,1.8),(1.2,1.8),(1.25,1.85),(1.3,1.8)]:
      FILTERS[f"{p}+量比{vlo:g}-{vhi:g}+换手比{tlo:g}-{thi:g}"]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,tlo=tlo,thi=thi: x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and x["turnover_ratio"] is not None and tlo<=x["turnover_ratio"]<=thi


# V9 dense local search around the best RSI48-67 / participation 1.2-1.8 region.
# Volume ratio and turnover ratio bounds are varied independently to measure incremental value.
FINE_GRID_FILTERS=[]
_FINE_RSI=[(47,66),(47,67),(48,66),(48,67),(49,66),(49,67)]
_FINE_VOL=[(1.10,1.70),(1.15,1.75),(1.20,1.75),(1.20,1.80),(1.25,1.75),(1.25,1.80),(1.30,1.80)]
_FINE_TURN=[(1.10,1.70),(1.15,1.75),(1.20,1.75),(1.20,1.80),(1.25,1.75),(1.25,1.80),(1.30,1.80)]
for rlo,rhi in _FINE_RSI:
    p=f"RSI{rlo}-{rhi}"
    for vlo,vhi in _FINE_VOL:
        for tlo,thi in _FINE_TURN:
            name=f"{p}+量比{vlo:g}-{vhi:g}+换手比{tlo:g}-{thi:g}"
            FILTERS[name]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,tlo=tlo,thi=thi: (
                x["rsi"] is not None and rlo<=x["rsi"]<=rhi and
                x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and
                x["turnover_ratio"] is not None and tlo<=x["turnover_ratio"]<=thi)
            FINE_GRID_FILTERS.append(name)
            macd_name=name+"+MACD柱改善"
            FILTERS[macd_name]=lambda x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,tlo=tlo,thi=thi: (
                x["macd_rising"] and x["rsi"] is not None and rlo<=x["rsi"]<=rhi and
                x["volume_ratio"] is not None and vlo<=x["volume_ratio"]<=vhi and
                x["turnover_ratio"] is not None and tlo<=x["turnover_ratio"]<=thi)
            FINE_GRID_FILTERS.append(macd_name)


def rank_values(values):
 pairs=sorted((v,i) for i,v in enumerate(values))
 ranks=[0.0]*len(values); k=0
 while k<len(pairs):
  z=k+1
  while z<len(pairs) and pairs[z][0]==pairs[k][0]: z+=1
  avg=(k+1+z)/2
  for q in range(k,z): ranks[pairs[q][1]]=avg
  k=z
 return ranks

def corr_report(bycode):
 allv=[];allt=[];per=[]
 for code,rows in bycode.items():
  pairs=[(x["volume_ratio"],x["turnover_ratio"]) for x in rows.values() if x["volume_ratio"] is not None and x["turnover_ratio"] is not None]
  if len(pairs)<30: continue
  v=[x[0] for x in pairs]; t=[x[1] for x in pairs]
  allv.extend(v); allt.extend(t)
  try: pc=statistics.correlation(v,t); sc=statistics.correlation(rank_values(v),rank_values(t))
  except Exception: pc=sc=None
  per.append({"code":code,"observations":len(pairs),"pearson":round(pc,4) if pc is not None else None,"spearman":round(sc,4) if sc is not None else None})
 try: p=statistics.correlation(allv,allt); sp=statistics.correlation(rank_values(allv),rank_values(allt))
 except Exception: p=sp=None
 vset=set();tset=set()
 for code,rows in bycode.items():
  for day,x in rows.items():
   if x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=1.8:vset.add((code,day))
   if x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=1.8:tset.add((code,day))
 inter=len(vset&tset); union=len(vset|tset)
 return {"observations":len(allv),"pearson":round(p,4) if p is not None else None,"spearman":round(sp,4) if sp is not None else None,
 "perStock":per,"signalOverlap":{"volumeSignals":len(vset),"turnoverSignals":len(tset),"intersection":inter,"union":union,"jaccardPct":round(inter/union*100,2) if union else None,
 "volumeCoverageByTurnoverPct":round(inter/len(vset)*100,2) if vset else None,"turnoverCoverageByVolumePct":round(inter/len(tset)*100,2) if tset else None}}

def stats(eq,trades,dates,regimes):
 if not eq:return {"trades":0}
 rets=[];p=1.0
 for x in eq: rets.append(x/p-1 if p else 0);p=x
 peak=1.;dd=0.
 for x in eq: peak=max(peak,x);dd=min(dd,x/peak-1)
 vol=statistics.pstdev(rets)*math.sqrt(252) if len(rets)>1 else 0
 sh=statistics.mean(rets)*252/vol if vol else None
 wins=[x["returnPct"] for x in trades if x["returnPct"]>0]
 losses=[x["returnPct"] for x in trades if x["returnPct"]<0]
 byreg={}
 for rg in ("bull","bear","sideways","unknown"):
  rr=[rets[i] for i,d in enumerate(dates) if i<len(rets) and regimes.get(d)==rg]
  byreg[rg]=round((math.prod(1+x for x in rr)-1)*100,2) if rr else None
 years=max(len(rets)/252,1/252)
 return {"totalReturnPct":round((eq[-1]-1)*100,2),
 "annualizedReturnPct":round((eq[-1]**(1/years)-1)*100,2) if eq[-1]>0 else -100,
 "maxDrawdownPct":round(dd*100,2),"sharpe":round(sh,3) if sh is not None else None,
 "trades":len(trades),"winRatePct":round(len(wins)/len(trades)*100,2) if trades else 0,
 "profitFactor":round(sum(wins)/abs(sum(losses)),3) if losses and wins else None,
 "marketRegimeReturnsPct":byreg}

def main():
 raw=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
 # Use the modal latest session as the common completed session; ignore one stray future-dated bar.
 raw_items=raw.get("items") or []
 latest=[engine.normalize_market_date((x.get("history") or [{}])[-1].get("date")) for x in raw_items if x.get("history")]
 target=max(set(latest),key=latest.count) if latest else None
 items=[];excluded=[]
 for item in raw_items:
  bars=item.get("history") or []; dates=[engine.normalize_market_date(x.get("date")) for x in bars]
  reasons=[]
  if len(bars)<260: reasons.append("history_below_260_sessions")
  if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
  if item.get("dataStatus"): reasons.append("cached_or_degraded_data")
  if not dates or dates[-1]!=target or (item.get("asOf") and engine.normalize_market_date(item["asOf"])!=dates[-1]): reasons.append("not_current_common_session")
  if len(set(dates))!=len(dates) or dates!=sorted(dates): reasons.append("duplicate_or_unsorted_dates")
  for bar in bars:
   try:
    op,high,low,close=(float(bar[k]) for k in ("open","high","low","close"))
    if min(op,high,low,close)<=0 or high<max(op,close,low) or low>min(op,close,high): raise ValueError("invalid_ohlc")
   except Exception:
    reasons.append("invalid_ohlc");break
  if reasons: excluded.append({"code":str(item.get("code")),"reasons":sorted(set(reasons)),"bars":len(bars),"latestDate":dates[-1] if dates else None})
  else: items.append(item)
 audit={"passed":len(items)>=50,"rawItemCount":len(raw_items),"eligibleItemCount":len(items),"excludedItemCount":len(excluded),"targetDate":target,"excluded":excluded,"issues":[] if len(items)>=50 else ["eligible stock universe below 50"],"policy":"Modal latest completed session; >=260 bars, forward-adjusted, valid OHLC, common session."}
 if not audit.get("passed") or len(items)<50: raise RuntimeError("Universe gate failed: "+json.dumps(audit))
 # Benchmark regime labels are supplementary diagnostics for this factor-only study.
 # Do not let a separate broad-index data-source failure block the MA10 factor backtest.
 # Market-rotation research must use the project's 588110 vane history in its own workflow.
 regime_source={"status":"unavailable","code":None,"provider":None,"reason":None}
 regimes={}
 try:
  broad_code,broad,source=engine.fetch_broad_market_index([bar.get("date") for item in items for bar in (item.get("history") or [])])
  regimes=ind.market_regimes(broad)
  regime_source={"status":"available","code":broad_code,"provider":source,"reason":None}
 except Exception as exc:
  regime_source["reason"]=str(exc)[:1600]
 bycode={};dates_all=set();buy_events={};sell_events={}
 for item in items:
  bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
  feat,_,_=ind.build_features(bars)
  closes=[float(b["close"]) for b in bars]
  mas=[sum(closes[i-9:i+1])/10 if i>=9 else None for i in range(len(bars))]
  rows=[]
  for i,f in enumerate(feat):
   d=f["date"];dates_all.add(d)
   # 60-session volume-weighted closing-price distribution proxy (not exchange chip data).
   lo=max(0,i-59); hist=bars[lo:i+1]
   total=sum(float(z.get("volume") or 0) for z in hist)
   profit=(sum(float(z.get("volume") or 0) for z in hist if float(z["close"])<=closes[i])/total*100) if total>0 else None
   weighted=(sum(float(z.get("volume") or 0)*float(z["close"]) for z in hist)/total) if total>0 else None
   concentration=((max(float(z["close"]) for z in hist)-min(float(z["close"]) for z in hist))/weighted) if weighted else None
   prev=feat[i-1] if i else {}
   macd=f["hist"]
   rows.append({"date":d,"bar":bars[i],"close":closes[i],"ma10":mas[i],
    "rsi":f["rsi14"],"volume_ratio":f["volume_ratio20"],"turnover_ratio":f["turnover_ratio20"],
    "macd":macd,"macd_rising":macd is not None and prev.get("hist") is not None and macd>prev["hist"],
    "macd_cross":macd is not None and prev.get("hist") is not None and prev["hist"]<=0<macd,
    "k":f["k"],"d":f["d"],"kdj_cross":f["k"] is not None and f["d"] is not None and prev.get("k") is not None and prev.get("d") is not None and prev["k"]<=prev["d"] and f["k"]>f["d"],
    "chip_profit":profit,"chip_concentration":concentration})
  code=str(item["code"]);bycode[code]={x["date"]:x for x in rows}
  for i in range(2,len(rows)-1):
   a,b,c,nxt=rows[i-2],rows[i-1],rows[i],rows[i+1]
   if None in (a["ma10"],b["ma10"],c["ma10"]):continue
   if a["close"]<=a["ma10"] and b["close"]>b["ma10"] and c["close"]>c["ma10"]:
    ev={"code":code,"row":nxt,"signal":c,"strength":c["close"]/c["ma10"]-1}
    buy_events.setdefault(nxt["date"],[]).append(ev)
   if b["close"]<b["ma10"] and c["close"]<c["ma10"]:
    sell_events.setdefault(nxt["date"],[]).append(code)
 dates=sorted(dates_all)
 if len(dates)<500:raise RuntimeError("Insufficient stock sessions: "+str(len(dates)))
 regime_coverage_pct=round(sum(1 for d in dates if d in regimes)/len(dates)*100,2) if dates else 0
 regimes={d:regimes.get(d,"unknown") for d in dates}
 def run(filter_fn,date_list=None):
  active_dates=date_list or dates
  cash=1.;pos={};eq=[];trades=[];total_buy_fees=0.;total_sell_fees=0.
  for day in active_dates:
   sold_today=set()
   for code in sell_events.get(day,[]):
    if code not in pos:continue
    row=bycode[code].get(day)
    if not row:continue
    op=float(row["bar"].get("open") or row["close"]);p=pos.pop(code)
    notional=p["shares"]*op
    sell_fee=notional*SELL_COST_RATE
    proceeds=notional-sell_fee
    total_sell_fees+=sell_fee
    trades.append({"code":code,"entryDate":p["date"],"exitDate":day,
      "returnPct":(proceeds/p["capital"]-1)*100,"entryCost":round(p["capital"],8),
      "exitNotional":round(notional,8),"sellFees":round(sell_fee,8)})
    cash+=proceeds;sold_today.add(code)
   candidates=[e for e in buy_events.get(day,[]) if e["code"] not in pos and e["code"] not in sold_today and filter_fn(e["signal"])]
   candidates.sort(key=lambda e:(-e["strength"],e["code"]))
   for e in candidates:
    if len(pos)>=SLOTS or cash<=1e-9:break
    code=e["code"];row=e["row"];op=float(row["bar"].get("open") or row["close"])
    prevclose=e["signal"]["close"]
    if prevclose and op>=prevclose*1.095:continue
    capital=min(cash,1/SLOTS)
    shares=capital/(op*(1+BUY_COST_RATE))
    notional=shares*op;buy_fee=notional*BUY_COST_RATE
    cash-=notional+buy_fee;total_buy_fees+=buy_fee
    pos[code]={"shares":shares,"capital":notional+buy_fee,"date":day}
   nav=cash+sum(p["shares"]*(bycode[c].get(day,{}).get("close") or p["capital"]/p["shares"])*(1-SELL_COST_RATE) for c,p in pos.items())
   eq.append(nav)
  if active_dates:
   day=active_dates[-1]
   for code,p in pos.items():
    row=bycode[code].get(day);px=row["close"] if row else p["capital"]/p["shares"]
    notional=p["shares"]*px;sell_fee=notional*SELL_COST_RATE
    total_sell_fees+=sell_fee
    trades.append({"code":code,"entryDate":p["date"],"exitDate":day,
      "returnPct":((notional-sell_fee)/p["capital"]-1)*100,"reason":"期末按净清算价值估值",
      "entryCost":round(p["capital"],8),"exitNotional":round(notional,8),"sellFees":round(sell_fee,8)})
  result=stats(eq,trades,active_dates,regimes)
  result["estimatedBuyFeesPctOfInitialCapital"]=round(total_buy_fees*100,4)
  result["estimatedSellFeesPctOfInitialCapital"]=round(total_sell_fees*100,4)
  result["estimatedTotalFeesPctOfInitialCapital"]=round((total_buy_fees+total_sell_fees)*100,4)
  result["costModel"]="buy 0.126%; sell 0.176%; includes assumed slippage"
  return result
 results={k:run(v) for k,v in FILTERS.items()}
 # Comparable portfolio window: align stock-factor research with the certified 588110/ETF history.
 etf_raw=json.loads((ROOT/"recommendations.json").read_text(encoding="utf-8"))
 vane=next((x for x in etf_raw.get("items",[]) if str(x.get("code"))=="588110"),None)
 vane_bars=sorted((vane or {}).get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
 common_start=engine.normalize_market_date(vane_bars[0]["date"]) if vane_bars else None
 common_end=engine.normalize_market_date(vane_bars[-1]["date"]) if vane_bars else None
 common_dates=[d for d in dates if common_start and common_start<=d<=common_end]
 common_filter_names=["MA10基准","量比1.2-1.8","RSI42-65+量比1.05-1.6",
  "RSI47-67+量比1.2-1.75+换手比1.1-1.7",
  "RSI48-66+量比1.1-1.7+换手比1.2-1.75"]
 common_window_results={name:run(FILTERS[name],common_dates) for name in common_filter_names if name in FILTERS}
 common_window={"start":common_start,"end":common_end,"sessions":len(common_dates),
  "universeStocks":len(bycode),"portfolioSlots":SLOTS,"results":common_window_results,
  "note":"Same 4-slot equal-capital portfolio model and normal transaction costs; pre-window positions reset to cash; MA10 features retain full-history warmup."}
 # Conditional diagnostics: overlap is measured only on actual MA10-confirmed entry events,
 # not across every stock-day in the universe.
 event_rows=[e["signal"] for day,events in buy_events.items() for e in events]
 vol_events=[x for x in event_rows if x["volume_ratio"] is not None and 1.2<=x["volume_ratio"]<=1.8]
 turn_events=[x for x in event_rows if x["turnover_ratio"] is not None and 1.2<=x["turnover_ratio"]<=1.8]
 both_events=[x for x in event_rows if x["volume_ratio"] is not None and x["turnover_ratio"] is not None and 1.2<=x["volume_ratio"]<=1.8 and 1.2<=x["turnover_ratio"]<=1.8]
 vol_keys={(e["code"],e["signal"]["date"]) for day,events in buy_events.items() for e in events if e["signal"]["volume_ratio"] is not None and 1.2<=e["signal"]["volume_ratio"]<=1.8}
 turn_keys={(e["code"],e["signal"]["date"]) for day,events in buy_events.items() for e in events if e["signal"]["turnover_ratio"] is not None and 1.2<=e["signal"]["turnover_ratio"]<=1.8}
 overlap_keys=vol_keys & turn_keys
 conditional_overlap={"ma10BuyEvents":len(event_rows),"volumeBandEvents":len(vol_keys),"turnoverBandEvents":len(turn_keys),"bothBandsEvents":len(overlap_keys),"jaccardPct":round(len(overlap_keys)/len(vol_keys|turn_keys)*100,2) if vol_keys|turn_keys else None,"volumeCoverageByTurnoverPct":round(len(overlap_keys)/len(vol_keys)*100,2) if vol_keys else None,"turnoverCoverageByVolumePct":round(len(overlap_keys)/len(turn_keys)*100,2) if turn_keys else None}
 correlation=corr_report(bycode)
 ranked=sorted([{"filter":k,**v} for k,v in results.items()],key=lambda x:x.get("sharpe") if x.get("sharpe") is not None else -999,reverse=True)
 report={"version":"ma10-auxiliary-factor-research.11","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
 "dataAsOf":raw.get("asOf"),"universe":{"stocks":len(bycode),"sessions":len(dates),"start":dates[0],"end":dates[-1],"regimeCoveragePct":regime_coverage_pct,"regimeSource":regime_source,"eligibleAudit":audit},
 "method":{"entry":"Only prior close <= MA10 then two consecutive closes > MA10; fill next session open.",
 "exit":"Only two consecutive closes < MA10; fill next session open. No indicator can trigger exits.",
 "auxiliary":"Filters only gate entry candidates after MA10 confirmation.",
 "costs":{"model":"Net of estimated transaction costs on every entry and exit; equity is marked to net liquidation value.","commission":"0.025% each side (assumption; replace with user's actual broker rate when known)","transferFee":"0.001% each side","stampDuty":"0.05% sell side, based on current reduced A-share securities stamp duty","slippage":"0.10% each side (assumption)","buyAllIn":"0.126% per buy","sellAllIn":"0.176% per sell","minimumCommission":"RMB 5 minimum not modeled because portfolio is normalized; this may understate costs for small orders."},
 "validation":"Single full-history comparison; no train/validation/test split per user request. Uses the union of stock trading dates. Broad-index regime labels are supplementary only; if benchmark data validation fails, the MA10 factor backtest still runs and regime breakdown remains unknown. Market-rotation results are not inferred from this report.",
 "portfolio":"Four equal-capital slots; breakout strength ranking; idle cash retained.",
 "chipProxy":"60-session volume-weighted closing-price distribution. Approximation only; not actual exchange chip distribution.",
 "PE":"Not calculated: current historical daily dataset contains no point-in-time PE series; current PE cannot be backfilled as historical PE."},
 "correlationAndOverlap":correlation,"ma10EntryEventOverlap":conditional_overlap,"filters":list(FILTERS),"results":results,"commonWindowComparison":common_window,"rankingBySharpe":ranked,
 "rankingByReturn":sorted([{"filter":k,**v} for k,v in results.items()],key=lambda x:x.get("totalReturnPct",-999),reverse=True),
 "rankingByDrawdown":sorted([{"filter":k,**v} for k,v in results.items()],key=lambda x:x.get("maxDrawdownPct",0),reverse=True),
 "limitations":["Surviving-stock universe only; delisted/ST history not reconstructed.",
 "Limit-up/down and suspended-trading execution approximations remain.",
 "Results deduct assumed commission, transfer fee, sell-side stamp duty and slippage; minimum RMB 5 commission is not modeled.",
 "Full-history ranking is exploratory and is not independent out-of-sample validation.",
 "Normal transaction costs are assumptions; actual broker commission and minimum fees may differ.",
 "Same-day re-entry into a symbol just sold is blocked to avoid artificial churn.",
 "Fine-grid comparisons include RSI, volume/turnover ratio bands, and MACD-cross intersections; exploratory screening only.",
 "Second refinement adds narrower RSI/participation bands and MACD-cross conjunctions with volume and turnover ratios.",
 "Third refinement locally searches RSI and volume/turnover ratio thresholds around the strongest previous bands.",
 "Fourth refinement uses denser RSI/volume/turnover grids and reports Pearson/Spearman correlations and signal overlap for the two participation proxies.",
 "Fifth refinement narrows RSI bands and participation thresholds around the best net-of-cost candidate, including MACD histogram-improvement intersections.",
 "Sixth refinement independently varies volume-ratio and turnover-ratio bounds to test their incremental contribution.",
 "Chip distribution is a closing-price volume proxy, not actual shareholder cost distribution.",
 "PE factor excluded because point-in-time historical PE is absent from the available dataset."],
 "fineGridSummary":{
 "filtersTested":len(FINE_GRID_FILTERS),
 "rankingByReturn":sorted([{"filter":k,**results[k]} for k in FINE_GRID_FILTERS],key=lambda x:x.get("totalReturnPct",-999),reverse=True)[:20],
 "rankingBySharpe":sorted([{"filter":k,**results[k]} for k in FINE_GRID_FILTERS],key=lambda x:x.get("sharpe",-999),reverse=True)[:20]
 },
 "desktopToolCoreComparison":{
 "desktopCoreRule":"MA10 double-close confirmation for entries and exits; this is the core timing rule only, not the full multi-factor Top4 ranker.",
 "baseline":results["MA10基准"],
 "bestFineGridByReturn":sorted([{"filter":k,**results[k]} for k in FINE_GRID_FILTERS],key=lambda x:x.get("totalReturnPct",-999),reverse=True)[0],
 "bestFineGridBySharpe":sorted([{"filter":k,**results[k]} for k in FINE_GRID_FILTERS],key=lambda x:x.get("sharpe",-999),reverse=True)[0],
 "scopeWarning":"The available historical daily dataset does not reconstruct point-in-time financial-quality/valuation/growth inputs or the complete production Top4 score. This is a same-engine comparison against the desktop tool's MA10 core trigger, not a full end-to-end reproduction of its live Top4 ranking."
 },
 "status":"RESEARCH_ONLY"}
 OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
 print(json.dumps({"asOf":report["dataAsOf"],"stocks":len(bycode),"sessions":len(dates),"top":ranked[:12]},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
