#!/usr/bin/env python3
"""Cross-sectional, point-in-time sector rotation and stock selection validation."""
import datetime as dt, json, math, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
import stock_stop_grid_walkforward as grid
ROOT=Path(__file__).resolve().parents[1]
STOCK=ROOT/"stock-pool-data.json"; POOL=ROOT/"stock-pool.json"; ETF=ROOT/"recommendations.json"
OUT=ROOT/"stock-sector-rotation-ranked-validation.json"
V20="V20_R01_T01_W01_S0.40"
COSTS=(1.0,1.5,2.0)
# Sector sleeves; ambiguous stocks are excluded in directional regimes and retained in neutral regimes.
TECH={"002049","300476","603019","601138","300408","002384","300394","300502","301308","688036","688017","688005","688002","688001","300604","688981","688256","688041","688012","688008","002371","603501","603296","002938","000100","000725","300433","300115","002475","002241","601869","600522","600498"}
DEF={"600930","601868","001376","601398","601288","000723","601336","601319","601628","601601","601658","601528","601988","600015","601318","600036","601088","601939","600348","601187","000552","601699","601229","600039","600900","600740","601225","600674","601991","003816","601985","600905","600985","000983","601898","600938","600795","600011","601857","000993","300164","601825","600886","600025","600050","601728","600941"}
THRESHOLDS=(0.25,0.40,0.60)
def date(x): return engine.normalize_market_date(x)
def make_regimes(etf):
    v=next((x for x in etf["items"] if str(x.get("code"))=="588110"),None)
    if not v or v.get("adjustment")!="前复权" or v.get("historyCoverage")!="Baostock ETF全历史": raise RuntimeError("588110全历史认证失败")
    bars=sorted(v["history"],key=lambda x:date(x["date"]))
    if len(bars)<260: raise RuntimeError("588110历史不足")
    c=[float(x["close"]) for x in bars]; raw=[]
    for i in range(len(c)):
        if i<19: raw.append("UNKNOWN"); continue
        m10=sum(c[i-9:i+1])/10; m20=sum(c[i-19:i+1])/20
        raw.append("BULL" if c[i]>m10 and m10>m20 else "BEAR" if c[i]<m10 and m10<m20 else "SIDEWAYS")
    labels={}
    for i,b in enumerate(bars):
        s=raw[i]
        if s in ("BULL","BEAR") and (i==0 or raw[i-1]!=s): s="SIDEWAYS"
        if s!="UNKNOWN": labels[date(b["date"])]=s
    return labels,{"bars":len(bars),"start":bars[0]["date"],"end":bars[-1]["date"],"days":{s:sum(v==s for v in labels.values()) for s in ("BULL","BEAR","SIDEWAYS")}}
def med(xs):
    xs=[x for x in xs if x is not None]
    return round(statistics.median(xs),3) if xs else None
def agg(rows,field):
    # Buckets already contain the selected fold metrics (full / inSample / outOfSample).
    # Do not index the fold a second time; that silently discarded every valid result.
    xs=[x for x in rows if x and x.get("totalReturnPct") is not None]
    if not xs:return {"stocks":0,"trades":0}
    keys=("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct")
    out={"stocks":len(xs),"trades":sum(x.get("trades",0) for x in xs)}
    for k in keys: out["median_"+k]=med([x.get(k) for x in xs])
    return out
def main():
    stock=json.loads(STOCK.read_text()); pool=json.loads(POOL.read_text()); etf=json.loads(ETF.read_text())
    items=[x for x in stock.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    assert len(items)==88 and stock.get("ok") is True and stock.get("valid")==88 and stock.get("fresh")==88 and stock.get("cached",0)==0 and not stock.get("unavailable"),"88只股票全历史认证失败"
    assert etf.get("ok") is True and len(etf.get("items",[]))==44 and etf.get("coverage",{}).get("valid")==44 and not etf.get("unavailable") and etf.get("asOf")==stock.get("asOf"),"44只ETF认证失败"
    universe={str(x["code"]) for x in items}
    if TECH&DEF or (TECH|DEF)-universe: raise RuntimeError("板块分类重复或超出正式池")
    labels,regime_audit=make_regimes(etf); filt=base.V20_FILTERS[V20]
    original=(base.BUY_COST,base.SELL_COST)
    # Build all stock rows and raw V20 entry signals before cross-sectional ranking.
    prepared={}; candidate_scores={}; data_audit=[]
    target=stock.get("asOf")
    for item in items:
        code=str(item["code"]); bars=sorted(item.get("history") or [],key=lambda x:date(x.get("date")))
        dates0=[date(x.get("date")) for x in bars]
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
        if item.get("dataStatus"): reasons.append("cached_or_degraded_data")
        if len(bars)<260: reasons.append("history_below_260_sessions")
        if not dates0 or dates0[-1]!=target: reasons.append("not_current_common_session")
        if len(set(dates0))!=len(dates0) or dates0!=sorted(dates0): reasons.append("duplicate_or_unsorted_dates")
        for bar in bars:
            try:
                op,hi,lo,cl=(float(bar[k]) for k in ("open","high","low","close"))
                if min(op,hi,lo,cl)<=0 or hi<max(op,cl,lo) or lo>min(op,cl,hi):
                    raise ValueError("invalid_ohlc")
            except Exception:
                reasons.append("invalid_ohlc"); break
        if reasons:
            data_audit.append({"code":code,"status":"EXCLUDED","bars":len(bars),"reasons":sorted(set(reasons))})
            continue
        rows,_,_=study.build_rows(bars); buy,sell=base.build_trade_signals(rows)
        data_audit.append({"code":code,"status":"ELIGIBLE","bars":len(rows),"reasons":[]})
        closes=[float(x["close"]) for x in bars]
        bydate={}
        for i,row in enumerate(rows):
            d=date(row["date"])
            r20=(closes[i]/closes[i-20]-1)*100 if i>=20 else None
            r60=(closes[i]/closes[i-60]-1)*100 if i>=60 else None
            # Momentum score is point-in-time and avoids future bars.
            score=(0.45*r20+0.55*r60) if r20 is not None and r60 is not None else None
            bydate[d]={"row":row,"score":score,"trend":bool(row.get("ma20") and row.get("ma60") and row["close"]>row["ma20"]>row["ma60"])}
        prepared[code]={"rows":rows,"buy":buy,"sell":sell,"bydate":bydate,"sector":"TECH" if code in TECH else "DEF" if code in DEF else "OTHER"}
        for day,cands in buy.items():
            d=date(day); state=labels.get(d,"UNKNOWN"); feat=bydate.get(d)
            if not feat or feat["score"] is None: continue
            sector=prepared[code]["sector"]
            allowed=(state=="SIDEWAYS" or state=="BULL" and sector=="TECH" or state=="BEAR" and sector=="DEF")
            if allowed:
                candidate_scores.setdefault(d,[]).append((code,feat["score"],feat["trend"],state))
    # Daily percentile rank among eligible, signal-triggered stocks; same-day ranks only.
    ranks={}
    for d,vals in candidate_scores.items():
        ordered=sorted(vals,key=lambda x:(x[2],x[1]),reverse=True)
        n=len(ordered)
        for i,(code,score,trend,state) in enumerate(ordered):
            ranks[(code,d)]={"rankPct":(i+1)/n,"score":score,"trend":trend,"state":state,"universe":n}
    variants=["V20_ALL","ROTATION_GATE","ROTATION_RS_TOP25","ROTATION_RS_TOP40","ROTATION_RS_TOP60","ROTATION_RS_TREND_TOP40"]
    buckets={(v,c,fold):[] for v in variants for c in COSTS for fold in ("full","inSample","outOfSample")}
    audit=[]; eligible=0; errors=[]
    for code,p in prepared.items():
        rows=p["rows"]; buy=p["buy"]; sell=p["sell"]; filt_buy={}
        for day,cands in buy.items():
            d=date(day); state=labels.get(d,"UNKNOWN"); sector=p["sector"]
            allowed=(state=="SIDEWAYS" or state=="BULL" and sector=="TECH" or state=="BEAR" and sector=="DEF")
            if allowed and cands:
                filt_buy[day]=cands
        split=max(1,min(len(rows)-1,int(len(rows)*0.70)))
        split_date=date(rows[split]["date"])
        variants_buy={"V20_ALL":buy,"ROTATION_GATE":filt_buy}
        for name,threshold in (("ROTATION_RS_TOP25",.25),("ROTATION_RS_TOP40",.40),("ROTATION_RS_TOP60",.60),("ROTATION_RS_TREND_TOP40",.40)):
            selected={}
            for day,cands in filt_buy.items():
                rk=ranks.get((code,date(day)))
                if rk and rk["rankPct"]<=threshold and (name!="ROTATION_RS_TREND_TOP40" or rk["trend"]):
                    selected[day]=cands
            variants_buy[name]=selected
        try:
            for cost in COSTS:
                base.BUY_COST=original[0]*cost; base.SELL_COST=original[1]*cost
                for v in variants:
                    res=grid.simulate(rows,code,filt,(variants_buy[v],sell),0,0,split)
                    for fold in ("full","inSample","outOfSample"): buckets[(v,cost,fold)].append(res.get(fold))
            eligible+=1; audit.append({"code":code,"status":"ELIGIBLE","sector":p["sector"],"bars":len(rows),"splitDate":rows[split]["date"]})
        except Exception as e:
            errors.append({"code":code,"error":str(e)}); audit.append({"code":code,"status":"ERROR","error":str(e)})
    base.BUY_COST,base.SELL_COST=original
    results=[]
    for v in variants:
        for cost in COSTS:
            results.append({"variant":v,"costMultiplier":cost,**{fold:agg(buckets[(v,cost,fold)],fold) for fold in ("full","inSample","outOfSample")}})
    eligible_codes=set(prepared)
    report={"version":"stock-sector-rotation-ranked-validation.2","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"dataAsOf":stock.get("asOf"),
      "universe":{"requested":88,"eligible":eligible,"excluded":88-eligible,"errors":len(errors),"tech":len(eligible_codes&TECH),"defensive":len(eligible_codes&DEF),"other":len(eligible_codes-TECH-DEF)},
      "marketRegimes":regime_audit,"method":{"entry":"V20 MA10 confirmation and original exits; next-session open execution","rotation":"BULL permits technology, BEAR permits defensive, SIDEWAYS permits all; new entries only","crossSectionalRank":"Among same-day V20 entry candidates allowed by the regime, rank 45% 20-day + 55% 60-day momentum; trend confirmation breaks ties; no future data","variants":variants,"thresholds":list(THRESHOLDS),"walkForward":"Per-stock chronological 70% IS / 30% OOS; selection based on IS only","costMultipliers":list(COSTS),"aggregation":"Cross-stock median; not pooled portfolio; research only","limitations":["Current selected-stock universe survivorship bias","Sector membership is fixed by current classification","Momentum ranks are within daily entry candidates, not a live investable pooled portfolio"]},
      "results":results,"errors":errors,"stockAudit":data_audit,"calculationAudit":audit,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"universe":report["universe"],"marketRegimes":regime_audit,"results":results},ensure_ascii=False),flush=True)
    if eligible<70 or errors: raise RuntimeError("严格OHLC认证后有效股票不足70只或存在计算错误")
if __name__=="__main__":main()
