#!/usr/bin/env python3
"""Reproducible A-share test of a selected OHLCV-only subset of Kakushadze 101 Alphas.
Formulas are independently implemented from the published paper definitions.
This is a research adapter, not WorldQuant BRAIN's private alpha library.
"""
import json, math
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"stock-pool-data.json"
OUT=ROOT/"worldquant-alpha101-research.json"
BUY_COST=0.00125
SELL_COST=0.00175
TOP_K=4
HORIZON=5

def rolling_corr(a,b,n):
    return a.rolling(n,min_periods=n).corr(b)

def build_panel(payload):
    rows=[]
    for item in payload.get("items",[]):
        if item.get("type")!="stock":
            continue
        for bar in item.get("history") or []:
            try:
                row={"code":str(item["code"]),"name":str(item.get("name") or ""),
                     "date":str(bar["date"])[:10]}
                for k in ("open","high","low","close","volume","amount"):
                    row[k]=float(bar.get(k) or 0)
                if row["open"]>0 and row["close"]>0 and row["high"]>0 and row["low"]>0 and row["volume"]>0:
                    rows.append(row)
            except (KeyError,TypeError,ValueError):
                continue
    df=pd.DataFrame(rows).drop_duplicates(["code","date"]).sort_values(["code","date"]).reset_index(drop=True)
    if df.empty:
        raise RuntimeError("No valid OHLCV rows")
    g=df.groupby("code",sort=False)
    df["dclose"]=g["close"].diff()
    df["dvol_log2"]=np.log(df["volume"].replace(0,np.nan)).groupby(df["code"]).diff(2)
    df["intraday"]=df["close"]/df["open"]-1
    # Cross-sectional ranks used by the original formula definitions.
    df["rank_dvol_log2"]=df.groupby("date")["dvol_log2"].rank(pct=True)
    df["rank_intraday"]=df.groupby("date")["intraday"].rank(pct=True)
    df["rank_open"]=df.groupby("date")["open"].rank(pct=True)
    df["rank_volume"]=df.groupby("date")["volume"].rank(pct=True)
    df["alpha002"]=np.nan
    df["alpha003"]=np.nan
    df["alpha006"]=np.nan
    df["alpha009"]=np.nan
    df["alpha012"]=np.nan
    df["alpha101"]=np.nan
    for code, idx in df.groupby("code").groups.items():
        x=df.loc[idx].sort_values("date")
        ix=x.index
        df.loc[ix,"alpha002"]=-rolling_corr(x["rank_dvol_log2"],x["rank_intraday"],6).values
        df.loc[ix,"alpha003"]=-rolling_corr(x["rank_open"],x["rank_volume"],10).values
        df.loc[ix,"alpha006"]=-rolling_corr(x["open"],x["volume"],10).values
        d=x["dclose"]
        dmin=d.rolling(5,min_periods=5).min()
        dmax=d.rolling(5,min_periods=5).max()
        a9=np.where((dmin>0)|(dmax<0),d,-d)
        df.loc[ix,"alpha009"]=a9
        df.loc[ix,"alpha012"]=np.sign(x["volume"].diff())*(-d)
        df.loc[ix,"alpha101"]=(x["close"]-x["open"])/((x["high"]-x["low"])+0.001)
    # Alpha#10 is cross-sectional rank of the same directional expression.
    # Alpha#10 uses a 4-session delta window; Alpha#9 uses 5 sessions.
    dmin4=df.groupby("code")["dclose"].rolling(4,min_periods=4).min().reset_index(level=0,drop=True)
    dmax4=df.groupby("code")["dclose"].rolling(4,min_periods=4).max().reset_index(level=0,drop=True)
    alpha10_raw=np.where((dmin4>0)|(dmax4<0),df["dclose"],-df["dclose"])
    df["alpha010"]=pd.Series(alpha10_raw,index=df.index).groupby(df["date"]).rank(pct=True)
    # Normalize every factor cross-sectionally; each rank is oriented so high is long.
    factors=["alpha002","alpha003","alpha006","alpha009","alpha010","alpha012","alpha101"]
    for col in factors:
        df[col+"_rank"]=df.groupby("date")[col].rank(pct=True)
    # Equal-weight ensemble; no fitted weights or validation-period tuning.
    df["alpha101_ensemble"]=df[[x+"_rank" for x in factors]].mean(axis=1,skipna=True)
    df["ensemble_factor_count"]=df[[x+"_rank" for x in factors]].notna().sum(axis=1)
    # Forward execution labels are used only in evaluation, never as model features.
    df["entry_open"]=g["open"].shift(-1)
    df["exit_close"]=g["close"].shift(-HORIZON)
    df["exit_date"]=g["date"].shift(-HORIZON)
    for horizon in (5,7):
        df[f"exit_close_{horizon}"]=g["close"].shift(-horizon)
        df[f"exit_date_{horizon}"]=g["date"].shift(-horizon)
    return df, factors

def metrics(frame, score_col, start, end, label, top_k=TOP_K, horizon=HORIZON, cost_mult=1.0, descending=True):
    part=frame[(frame.date>=start)&(frame.date<=end)].copy()
    exit_col=f"exit_close_{horizon}"
    exit_date_col=f"exit_date_{horizon}"
    part=part[(part[exit_date_col]<=end)&part.entry_open.notna()&part[exit_col].notna()]
    if score_col=="alpha101_ensemble":
        part=part[part.ensemble_factor_count>=4]
    dates=sorted(part.date.unique())
    selected=[]; trade_rows=[]
    for offset in range(0,len(dates),horizon):
        day=dates[offset]
        grp=part[part.date==day].sort_values(score_col,ascending=not descending).head(top_k)
        if len(grp)<top_k:
            continue
        rr=[]
        for _,r in grp.iterrows():
            gross=float(r[exit_col])/float(r.entry_open)-1
            net=(1-BUY_COST*cost_mult)*(1-SELL_COST*cost_mult)*(1+gross)-1
            rr.append(net)
            trade_rows.append(net)
        selected.append(float(np.mean(rr)))
    if not selected:
        return {"period":label,"periods":0,"trades":0}
    eq=np.cumprod([1+x for x in selected])
    peak=np.maximum.accumulate(np.r_[1.0,eq])[1:]
    dd=float(np.min(eq/peak-1))*100
    total=float(eq[-1]-1)*100
    ann=((float(eq[-1])**(252/(horizon*len(selected))))-1)*100 if eq[-1]>0 else None
    sd=float(np.std(selected,ddof=1)) if len(selected)>1 else 0
    sharpe=float(np.mean(selected)/sd*math.sqrt(252/horizon)) if sd>0 else None
    return {"period":label,"start":start,"end":end,"periods":len(selected),"trades":len(trade_rows),
            "returnPct":total,"annualizedPct":ann,"maxDrawdownPct":dd,"sharpe":sharpe,
            "winRatePct":float(np.mean(np.array(trade_rows)>0)*100),
            "meanPortfolio5dReturnPct":float(np.mean(selected)*100)}

def main():
    payload=json.loads(DATA.read_text(encoding="utf-8"))
    df,factors=build_panel(payload)
    dates=sorted(df.date.unique())
    if len(dates)<500:
        raise RuntimeError(f"Insufficient calendar history: {len(dates)}")
    train_end=dates[int(len(dates)*0.65)]
    validation_end=dates[int(len(dates)*0.82)]
    # Alpha definitions are fixed ex ante; validation is descriptive only.
    # Final holdout remains untouched and is not used to select the factor.
    rows=[]
    for factor in factors+["alpha101_ensemble"]:
        val=metrics(df,factor,train_end,validation_end,"validation")
        hold=metrics(df,factor,validation_end,dates[-1],"final_holdout")
        rows.append({"factor":factor,"validation":val,"finalHoldout":hold,
                     "holdoutPass":bool(hold.get("returnPct", -999)>0 and hold.get("sharpe",-999)>0.5 and hold.get("maxDrawdownPct",-999)>-15 and hold.get("trades",0)>=30)})
    robustness=[]
    for top_k in (2,4,6):
        for horizon in (5,7):
            for cost_mult in (1.0,2.0):
                robustness.append({"factor":"alpha101","topK":top_k,"horizonSessions":horizon,"costMultiplier":cost_mult,
                    "validation":metrics(df,"alpha101",train_end,validation_end,"validation",top_k,horizon,cost_mult),
                    "finalHoldout":metrics(df,"alpha101",validation_end,dates[-1],"final_holdout",top_k,horizon,cost_mult)})
    reverse_alpha101=metrics(df,"alpha101",validation_end,dates[-1],"final_holdout_reverse",4,5,1.0,False)
    # Five chronological folds across the full history. Formula definitions are fixed
    # from the public paper; these folds are diagnostic, not a substitute for prospective paper trading.
    walk_forward=[]
    fold_count=5
    fold_edges=[round(i*len(dates)/fold_count) for i in range(fold_count+1)]
    for top_k in (2,4,6):
        for cost_mult in (1.0,2.0):
            fold_rows=[]
            for fi in range(fold_count):
                lo=max(0,fold_edges[fi])
                hi=min(len(dates)-1,fold_edges[fi+1]-1)
                if hi<=lo:
                    continue
                fold_start,fold_end=dates[lo],dates[hi]
                m=metrics(df,"alpha101",fold_start,fold_end,f"wf_fold_{fi+1}",top_k,5,cost_mult)
                fold_rows.append(m)
            valid_folds=[x for x in fold_rows if x.get("periods",0)>=15]
            walk_forward.append({
                "factor":"alpha101","topK":top_k,"horizonSessions":5,
                "costMultiplier":cost_mult,"folds":fold_rows,
                "eligibleFolds":len(valid_folds),
                "positiveFolds":sum(x.get("returnPct",0)>0 for x in valid_folds),
                "positiveFoldPct":(sum(x.get("returnPct",0)>0 for x in valid_folds)/len(valid_folds)*100) if valid_folds else None,
                "medianFoldReturnPct":float(np.median([x["returnPct"] for x in valid_folds])) if valid_folds else None,
                "worstFoldReturnPct":min([x["returnPct"] for x in valid_folds]) if valid_folds else None,
                "maxFoldDrawdownPct":min([x.get("maxDrawdownPct",0) for x in valid_folds]) if valid_folds else None
            })
    result={"version":"worldquant-alpha101-subset-1.2","generatedAt":pd.Timestamp.utcnow().isoformat(),
      "dataAsOf":payload.get("asOf"),"universeCount":int(df.code.nunique()),"calendarDays":len(dates),
      "split":{"trainEnd":train_end,"validationEnd":validation_end,"finalHoldoutStart":validation_end},
      "source":{"paper":"Kakushadze (2016), 101 Formulaic Alphas","paperUrl":"https://arxiv.org/abs/1601.00991",
                "publicImplementations":["https://github.com/yli188/WorldQuant_alpha101_code","https://github.com/lvlh2/alpha101"],
                "implementation":"Independent OHLCV-only implementation of Alpha 2,3,6,9,10,12,101 plus equal-rank ensemble."},
      "execution":{"signal":"after close","entry":"next session open","exit":"5th session close","topK":TOP_K,
                   "buyCost":BUY_COST,"sellCost":SELL_COST,"nonOverlappingCohorts":True},
      "results":rows,"alpha101RobustnessGrid":robustness,"alpha101WalkForward":walk_forward,"alpha101ReverseSignalControl":reverse_alpha101,
      "dataLimitations":["Current surviving-stock universe only; historical delisted/ST constituents not reconstructed.",
       "No point-in-time universe, historical ST/suspension/limit-up fill simulation or market impact.",
       "VWAP, industry neutralization and market-cap-dependent formulas are omitted; only formulas supported by available OHLCV are tested.",
       "No factor weights were trained or tuned; equal-rank ensemble is a transparent baseline.",
       "Results are research-only and cannot be promoted without repeated walk-forward and cost-stress validation."]}
    result["status"]="RESEARCH_ONLY_NOT_PROMOTED"
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"universeCount":result["universeCount"],"split":result["split"],"results":rows,"status":result["status"]},ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
