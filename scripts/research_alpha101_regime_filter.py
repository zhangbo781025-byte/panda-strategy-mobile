#!/usr/bin/env python3
"""Test ex-ante market/stock trend filters for public Alpha101 #101 on A-share data."""
import datetime as dt, json, math
from pathlib import Path
import numpy as np
import pandas as pd
from research_worldquant_alpha101 import build_panel

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"stock-pool-data.json"
OUT=ROOT/"alpha101-regime-filter-research.json"

def add_filters(df, payload):
    x=df.copy()
    g=x.groupby('code',sort=False)
    x['ma10']=g['close'].transform(lambda s:s.rolling(10,min_periods=10).mean())
    x['ma10_lag5']=g['ma10'].shift(5)
    x['stock_trend_ok']=(x['close']>x['ma10']) & (x['ma10']>x['ma10_lag5'])
    market=payload.get('marketVane') or []
    m=pd.DataFrame(market)
    if m.empty:
        x['market_trend_ok']=False
    else:
        m['date']=m['date'].astype(str).str[:10]
        m['close']=pd.to_numeric(m['close'],errors='coerce')
        m=m.sort_values('date').drop_duplicates('date')
        m['ma20']=m['close'].rolling(20,min_periods=20).mean()
        m['market_trend_ok']=m['close']>m['ma20']
        x=x.merge(m[['date','market_trend_ok']],on='date',how='left')
        x['market_trend_ok']=x['market_trend_ok'].fillna(False).astype(bool)
    return x

def evaluate(frame, start, end, label, filt, cost_mult=1.0, top_k=4, horizon=5):
    part=frame[(frame.date>=start)&(frame.date<=end)].copy()
    if filt=='stock_trend': part=part[part.stock_trend_ok]
    elif filt=='market_trend': part=part[part.market_trend_ok]
    elif filt=='both': part=part[part.stock_trend_ok & part.market_trend_ok]
    exit_col=f'exit_close_{horizon}'; date_col=f'exit_date_{horizon}'
    part=part[(part[date_col]<=end)&part.entry_open.notna()&part[exit_col].notna()]
    dates=sorted(part.date.unique()); cohorts=[]; trades=[]
    for offset in range(0,len(dates),horizon):
        day=dates[offset]
        grp=part[part.date==day].sort_values('alpha101',ascending=False).head(top_k)
        if len(grp)<top_k: continue
        rr=[]
        for _,r in grp.iterrows():
            gross=float(r[exit_col])/float(r.entry_open)-1
            net=(1-0.00125*cost_mult)*(1-0.00175*cost_mult)*(1+gross)-1
            rr.append(net); trades.append(net)
        cohorts.append(float(np.mean(rr)))
    if not cohorts:
        return {'period':label,'periods':0,'trades':0,'returnPct':None,'maxDrawdownPct':None,'sharpe':None}
    eq=np.cumprod([1+r for r in cohorts]); peak=np.maximum.accumulate(np.r_[1.0,eq])[1:]
    dd=float(np.min(eq/peak-1))*100; total=float(eq[-1]-1)*100
    sd=float(np.std(cohorts,ddof=1)) if len(cohorts)>1 else 0
    return {'period':label,'start':start,'end':end,'periods':len(cohorts),'trades':len(trades),
      'returnPct':total,'annualizedPct':((float(eq[-1])**(252/(horizon*len(cohorts))))-1)*100 if eq[-1]>0 else None,
      'maxDrawdownPct':dd,'sharpe':float(np.mean(cohorts)/sd*math.sqrt(252/horizon)) if sd>0 else None,
      'winRatePct':float(np.mean(np.array(trades)>0)*100),'positiveCohorts':sum(r>0 for r in cohorts)}

def main():
    payload=json.loads(DATA.read_text(encoding='utf-8'))
    df,_=build_panel(payload); df=add_filters(df,payload)
    dates=sorted(df.date.unique())
    if len(dates)<500: raise RuntimeError('Insufficient calendar history')
    train_end=dates[int(len(dates)*.65)]; val_end=dates[int(len(dates)*.82)]
    folds=[]; edges=[round(i*len(dates)/5) for i in range(6)]
    for i in range(5): folds.append((dates[edges[i]],dates[min(len(dates)-1,edges[i+1]-1)]))
    rows=[]
    for filt in ('none','stock_trend','market_trend','both'):
      for cost in (1.0,2.0):
        val=evaluate(df,train_end,val_end,'validation',filt,cost)
        hold=evaluate(df,val_end,dates[-1],'final_holdout',filt,cost)
        wf=[evaluate(df,a,b,f'fold_{i+1}',filt,cost) for i,(a,b) in enumerate(folds)]
        valid=[z for z in wf if z.get('periods',0)>=10]
        positive=sum((z.get('returnPct') or 0)>0 for z in valid)
        rows.append({'filter':filt,'costMultiplier':cost,'validation':val,'finalHoldout':hold,'walkForward':wf,
          'eligibleFolds':len(valid),'positiveFolds':positive,'positiveFoldPct':positive/len(valid)*100 if valid else None,
          'medianFoldReturnPct':float(np.median([z['returnPct'] for z in valid])) if valid else None,
          'maxFoldDrawdownPct':min([z.get('maxDrawdownPct') or 0 for z in valid]) if valid else None,
          'promoted':bool(cost==2 and hold.get('returnPct',-999)>0 and hold.get('sharpe',-999)>=1 and hold.get('maxDrawdownPct',-999)>=-15 and positive>=4 and len(valid)==5)})
    result={'version':'alpha101-regime-filter-1.0','generatedAt':dt.datetime.now(dt.timezone.utc).isoformat(),
      'dataAsOf':payload.get('asOf'),'universeCount':int(df.code.nunique()),'calendarDays':len(dates),
      'split':{'trainEnd':train_end,'validationEnd':val_end,'holdoutStart':val_end},
      'signal':'WorldQuant public Alpha101 #101, cross-sectional rank; no fitted weights',
      'filters':{'stock_trend':'close > MA10 and MA10 > MA10 five sessions ago','market_trend':'588110 close > MA20'},
      'execution':'signal after close; next session open entry; fifth session close exit; non-overlapping 5-session cohorts; 4 equal-weight stocks; buy cost 0.125%, sell cost 0.175%, both multiplied for stress test',
      'results':rows,'limitations':['91-stock current candidate universe; historical delisted/ST membership not reconstructed','No point-in-time sector classification or historical suspension/limit-up execution simulation','Market filter uses 588110, a growth-style ETF proxy, not a broad-market index','This is a filter study, not a live-trading recommendation']}
    result['status']='RESEARCH_ONLY_NOT_PROMOTED' if not any(r['promoted'] for r in rows) else 'CANDIDATE_REQUIRES_FURTHER_AUDIT'
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\\n',encoding='utf-8')
    print(json.dumps({'version':result['version'],'dataAsOf':result['dataAsOf'],'results':rows,'status':result['status']},ensure_ascii=False,indent=2))

if __name__=='__main__': main()
