#!/usr/bin/env python3
"""Dual-confirmed MA10 trigger research with indicator/chip entry filters.

All signals are calculated from completed daily bars. A confirmed signal is
executed at the next session open; daily bars cannot truthfully simulate a
pre-close fill after using the final closing price.
"""
import datetime as dt
import json, math, statistics
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"ma10-filter-research.json"
BUY_FEE=0.00125
SELL_FEE=0.00175
SLIPPAGE=0.001
MAX_POSITIONS=4

def mean(xs):
    return sum(xs)/len(xs) if xs else None

def sma(xs,n,i):
    return mean(xs[i-n+1:i+1]) if i>=n-1 else None

def rsi(closes,i,n=14):
    if i<n: return None
    ds=[closes[k]-closes[k-1] for k in range(i-n+1,i+1)]
    gains=sum(max(x,0) for x in ds); losses=sum(max(-x,0) for x in ds)
    return 100*gains/(gains+losses) if gains+losses else 50.0

def indicators(bars):
    c=[float(x["close"]) for x in bars]
    h=[float(x.get("high",x["close"])) for x in bars]
    l=[float(x.get("low",x["close"])) for x in bars]
    v=[float(x.get("volume",0) or 0) for x in bars]
    t=[float(x.get("turnover",0) or 0) for x in bars]
    ema12=ema26=signal= None
    macd=[]; kdj_k=50.; kdj_d=50.
    rows=[]
    for i,b in enumerate(bars):
        ema12=c[i] if ema12 is None else ema12+(2/13)*(c[i]-ema12)
        ema26=c[i] if ema26 is None else ema26+(2/27)*(c[i]-ema26)
        dif=ema12-ema26
        signal=dif if signal is None else signal+(2/10)*(dif-signal)
        hist=2*(dif-signal)
        lo=min(l[max(0,i-8):i+1]); hi=max(h[max(0,i-8):i+1])
        rsv=50 if hi==lo else (c[i]-lo)/(hi-lo)*100
        kdj_k=2/3*kdj_k+1/3*rsv; kdj_d=2/3*kdj_d+1/3*kdj_k
        vr= v[i]/mean(v[i-20:i]) if i>=20 and mean(v[i-20:i]) else None
        tr= t[i]/mean(t[i-20:i]) if i>=20 and mean(t[i-20:i]) else None
        ma10=sma(c,10,i)
        r=rsi(c,i)
        # Daily OHLCV chip proxy: rolling 120-session volume distributed
        # uniformly over each day's low-high interval, with recency weighting.
        chip_cost=chip_conc=profit_ratio=overhang=None
        start=max(0,i-119)
        lo_all=min(l[start:i+1]); hi_all=max(h[start:i+1])
        if i-start>=39 and hi_all>lo_all:
            bins=60; width=(hi_all-lo_all)/bins; dist=[0.0]*bins
            for j in range(start,i+1):
                weight=v[j]*math.exp(-(i-j)/60)
                a=max(0,min(bins-1,int((l[j]-lo_all)/width)))
                z=max(0,min(bins-1,int((h[j]-lo_all)/width)))
                if z<a: a,z=z,a
                for q in range(a,z+1): dist[q]+=weight/(z-a+1)
            total=sum(dist)
            if total:
                centers=[lo_all+(q+.5)*width for q in range(bins)]
                chip_cost=sum(x*y for x,y in zip(dist,centers))/total
                profit_ratio=sum(x for x,y in zip(dist,centers) if y<=c[i])/total
                overhang=sum(x for x,y in zip(dist,centers) if y>c[i])/total
                chip_conc=max(dist)/total
        rows.append({"date":str(b["date"])[:10],"open":float(b.get("open") or c[i]),
          "close":c[i],"high":h[i],"low":l[i],"volume":v[i],"turnover":t[i],
          "ma10":ma10,"rsi":r,"kdj_k":kdj_k,"kdj_d":kdj_d,"macd_hist":hist,
          "volume_ratio":vr,"turnover_ratio":tr,"chip_cost":chip_cost,
          "chip_concentration":chip_conc,"profit_ratio":profit_ratio,"overhang":overhang})
    # KDJ crossover and MACD histogram direction are point-in-time.
    for i,x in enumerate(rows):
        prev=rows[i-1] if i else None
        x["kdj_bull"]=bool(prev and x["kdj_k"]>x["kdj_d"] and prev["kdj_k"]<=prev["kdj_d"])
        x["macd_bull"]=bool(prev and x["macd_hist"]>prev["macd_hist"])
    return rows

def entry_filter(name,x):
    r=x["rsi"]; vr=x["volume_ratio"]; tr=x["turnover_ratio"]
    k=x["kdj_k"]; d=x["kdj_d"]; hist=x["macd_hist"]
    pc=x["profit_ratio"]; conc=x["chip_concentration"]; over=x["overhang"]
    tests={
      "MA10基准":True,
      "RSI温和强势(45-70)":r is not None and 45<=r<=70,
      "RSI低位反转(30-50)":r is not None and 30<=r<=50,
      "KDJ多头(K>D)":k is not None and k>d,
      "KDJ金叉":x["kdj_bull"],
      "MACD柱为正":hist is not None and hist>0,
      "MACD柱改善":x["macd_bull"],
      "成交量温和放大(1.2-3倍)":vr is not None and 1.2<=vr<=3,
      "换手率温和放大(1.2-3倍)":tr is not None and 1.2<=tr<=3,
      "量价齐升":vr is not None and vr>=1.5 and x["close"]>x["open"],
      "筹码获利盘适中(30-75%)":pc is not None and .30<=pc<=.75,
      "筹码集中且套牢盘低":conc is not None and over is not None and conc>=.04 and over<=.45,
      "RSI+成交量":r is not None and 35<=r<=65 and vr is not None and vr>=1.2,
      "KDJ+MACD":k is not None and k>d and hist is not None and hist>0,
      "RSI+KDJ+MACD":r is not None and 35<=r<=70 and k is not None and k>d and hist is not None and hist>0,
      "量能+换手率":vr is not None and tr is not None and vr>=1.2 and tr>=1.2,
      "筹码+MACD":pc is not None and .30<=pc<=.75 and hist is not None and hist>0,
      "RSI+量能+筹码":r is not None and 35<=r<=65 and vr is not None and vr>=1.2 and pc is not None and .30<=pc<=.75
    }
    return tests[name]

def stats(equity,trades):
    if not equity: return {}
    rets=[]; prev=1.0
    for x in equity:
        rets.append(x/prev-1 if prev else 0); prev=x
    years=max(len(rets)/252,1/252)
    cagr=((equity[-1])**(1/years)-1)*100 if equity[-1]>0 else -100
    peak=1.; dd=0.
    for x in equity:
        peak=max(peak,x); dd=min(dd,x/peak-1)
    vol=statistics.pstdev(rets)*math.sqrt(252) if len(rets)>1 else 0
    sh=statistics.mean(rets)*252/vol if vol else None
    wins=[x["returnPct"] for x in trades if x["returnPct"]>0]
    losses=[x["returnPct"] for x in trades if x["returnPct"]<0]
    return {"totalReturnPct":round((equity[-1]-1)*100,3),
      "annualizedReturnPct":round(cagr,3),"maxDrawdownPct":round(dd*100,3),
      "sharpe":round(sh,3) if sh is not None else None,"trades":len(trades),
      "winRatePct":round(len(wins)/len(trades)*100,2) if trades else 0,
      "profitFactor":round(sum(wins)/abs(sum(losses)),3) if losses and wins else None}

def simulate(series,dates,name):
    cash=1.; pos={}; equity=[]; trades=[]; previous=None
    bydate={code:{x["date"]:x for x in rows} for code,rows in series.items()}
    date_index={d:i for i,d in enumerate(dates)}
    for day in dates:
        idx=date_index[day]
        prior=dates[idx-2] if idx>=2 else None
        prior2=dates[idx-3] if idx>=3 else None
        # Both signal closes are known before the current session open.
        for code,p in list(pos.items()):
            row=bydate[code].get(day)
            sig1=bydate[code].get(prior) if prior else None
            sig2=bydate[code].get(previous) if previous else None
            if not row: continue
            if sig1 and sig2 and sig1["ma10"] is not None and sig2["ma10"] is not None and sig1["close"]<sig1["ma10"] and sig2["close"]<sig2["ma10"]:
                px=row["open"]*(1-SLIPPAGE)
                proceeds=p["shares"]*px*(1-SELL_FEE)
                cash+=proceeds
                trades.append({"code":code,"entryDate":p["entryDate"],"exitDate":day,
                  "returnPct":(proceeds/p["capital"]-1)*100})
                del pos[code]
            else:
                p["prev_below"]=bool(row["ma10"] is not None and row["close"]<row["ma10"])
        # Entry after two consecutive closes above MA10; execute next session open.
        candidates=[]
        if previous:
            for code,rows in bydate.items():
                if code in pos: continue
                z=rows.get(prior2); x=rows.get(prior); y=rows.get(previous)
                todayrow=rows.get(day)
                if not z or not x or not y or not todayrow or z["ma10"] is None or x["ma10"] is None or y["ma10"] is None: continue
                if z["close"]<=z["ma10"] and x["close"]>x["ma10"] and y["close"]>y["ma10"]:
                    if entry_filter(name,y):
                        candidates.append((code,todayrow))
        candidates.sort(key=lambda z:z[0])
        for code,row in candidates:
            if len(pos)>=MAX_POSITIONS or cash<=0: break
            # Avoid likely sealed limit-up; conservative 9.5% approximation.
            prevrow=bydate[code].get(previous)
            if prevrow and row["open"]>=prevrow["close"]*1.095: continue
            capital=min(cash,1/MAX_POSITIONS)
            fill=row["open"]*(1+SLIPPAGE)
            shares=capital*(1-BUY_FEE)/fill
            cash-=capital
            pos[code]={"shares":shares,"capital":capital,"entryDate":day}
        nav=cash
        for code,p in pos.items():
            row=bydate[code].get(day)
            if row: nav+=p["shares"]*row["close"]*(1-SELL_FEE-SLIPPAGE)
            else: nav+=p["capital"]
        equity.append(nav); previous=day
    if dates:
        last=dates[-1]
        for code,p in pos.items():
            row=bydate[code].get(last)
            px=row["close"] if row else 0
            proceeds=p["shares"]*px*(1-SELL_FEE-SLIPPAGE)
            trades.append({"code":code,"entryDate":p["entryDate"],"exitDate":last,
              "returnPct":(proceeds/p["capital"]-1)*100,"reason":"end_mark"})
    return stats(equity,trades)

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8"))
    items=raw.get("items") or []
    series={}
    for item in items:
        if item.get("type")!="stock": continue
        bars=item.get("history") or []
        if len(bars)<260: continue
        rows=indicators(bars)
        series[str(item["code"])]=rows
    dates=sorted(set(x["date"] for rows in series.values() for x in rows))
    variants=["MA10基准","RSI温和强势(45-70)","RSI低位反转(30-50)","KDJ多头(K>D)",
      "KDJ金叉","MACD柱为正","MACD柱改善","成交量温和放大(1.2-3倍)",
      "换手率温和放大(1.2-3倍)","量价齐升","筹码获利盘适中(30-75%)",
      "筹码集中且套牢盘低","RSI+成交量","KDJ+MACD","RSI+KDJ+MACD",
      "量能+换手率","筹码+MACD","RSI+量能+筹码"]
    results={n:simulate(series,dates,n) for n in variants}
    ranking=sorted([{"strategy":n,**v} for n,v in results.items()],
      key=lambda x:(x.get("annualizedReturnPct",-999)),reverse=True)
    report={"version":"ma10-filter-research.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"universe":{"stocks":len(series),"historyBarsMin":260,
      "source":raw.get("sourceSummary"),"turnoverAudit":raw.get("turnoverDataAudit")},
      "method":{"trigger":"Only two consecutive completed daily closes above/below MA10; indicators never trigger exits or entries independently.",
      "execution":"Signal confirmed at close; next session open execution. A final-close signal cannot be filled before that same close without intraday point-in-time data.",
      "portfolio":"Four equal capital slots; daily mark-to-market; 9.5% limit-up/down approximation; buy fee 0.125%, sell fee 0.175%, slippage 0.1% each side.",
      "chip":"Estimated from rolling 120 daily OHLCV bars; volume spread uniformly over each bar low-high range, exponential recency decay 60 sessions, 60 price bins. Not exchange-disclosed real holder cost distribution.",
      "limitations":["Survivorship bias: source is current surviving stock pool; delisted/ST history not reconstructed.",
      "Daily OHLCV cannot validate pre-close fills; next-open execution is used to avoid look-ahead bias.",
      "Limit-up/down block is approximate; historical ST-specific limits, suspensions, corporate actions and exact fills require further validation.",
      "Chip distribution is a proxy estimate, not true investor holdings."]},
      "results":results,"ranking":ranking,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"dataAsOf":report["dataAsOf"],"universe":report["universe"]["stocks"],
      "ranking":ranking[:10]},ensure_ascii=False),flush=True)

if __name__=="__main__": main()
