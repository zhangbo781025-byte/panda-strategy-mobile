#!/usr/bin/env python3
"""Point-in-time 588110 sector rotation test: technology in bull, defensives in bear."""
import datetime as dt, json, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
import stock_stop_grid_walkforward as grid

ROOT=Path(__file__).resolve().parents[1]
STOCK_SRC=ROOT/"stock-pool-data.json"
POOL_SRC=ROOT/"stock-pool.json"
ETF_SRC=ROOT/"recommendations.json"
OUT=ROOT/"stock-sector-rotation-validation.json"
V20_NAME="V20_R01_T01_W01_S0.40"
COSTS=(1.0,1.5,2.0)
# Explicit classification from the current 88-stock universe; ambiguous names are not forced into either sleeve.
TECH={
"002049","300476","603019","601138","300408","002384","300394","300502","301308",
"688036","688017","688005","688002","688001","300604","688981","688256","688041",
"688012","688008","002371","603501","603296","002938","000100","000725","300433",
"300115","002475","002241","601869","600522","600498"
}
DEFENSIVE={
"600930","601868","001376","601398","601288","000723","601336","601319","601628",
"601601","601658","601528","601988","600015","601318","600036","601088","601939",
"600348","601187","000552","601699","601229","600039","600900","600740","601225",
"600674","601991","003816","601985","600905","600985","000983","601898","600938",
"600795","600011","601857","000993","300164","601825","600886","600025"
}
# 600050/601728/600941 are telecom: defensive cash-flow/dividend exposure.
DEFENSIVE.update({"600050","601728","600941"})
VARIANTS=("V20_ALL","ROTATE_TECH_BULL_DEFENSIVE_BEAR","TECH_ONLY","DEFENSIVE_ONLY")
REGIMES=("BULL","BEAR","SIDEWAYS")

def regimes(etf):
    vane=next((x for x in etf.get("items",[]) if str(x.get("code"))=="588110"),None)
    if not vane or vane.get("adjustment")!="前复权" or vane.get("historyCoverage")!="Baostock ETF全历史":
        raise RuntimeError("588110前复权全历史缺失")
    bars=sorted(vane.get("history",[]),key=lambda x:engine.normalize_market_date(x.get("date")))
    if len(bars)<260: raise RuntimeError("588110历史不足260根")
    c=[float(x["close"]) for x in bars]; raw=[]
    for i in range(len(bars)):
        if i<19: raw.append("UNKNOWN"); continue
        m10=sum(c[i-9:i+1])/10; m20=sum(c[i-19:i+1])/20
        raw.append("BULL" if c[i]>m10 and m10>m20 else ("BEAR" if c[i]<m10 and m10<m20 else "SIDEWAYS"))
    labels={}
    for i,b in enumerate(bars):
        s=raw[i]
        # Two consecutive daily confirmations. First day of any state transition stays neutral.
        if s in ("BULL","BEAR") and (i==0 or raw[i-1]!=s): s="SIDEWAYS"
        if s!="UNKNOWN": labels[engine.normalize_market_date(b["date"])]=s
    return labels,{"source":"588110前复权日线","bars":len(bars),"start":bars[0]["date"],"end":bars[-1]["date"],
       "counts":{s:sum(v==s for v in labels.values()) for s in REGIMES},
       "confirmation":"连续两日确认，状态转换首日按震荡处理"}

def summary(rows):
    valid=[x for x in rows if x and x.get("trades",0)>0 and x.get("full")]
    if not valid: return {"activeStocks":0,"trades":0,"median_totalReturnPct":None,"median_maxDrawdownPct":None,"median_sharpe":None,"positiveStocks":0}
    def med(k,d=2):
        a=[x["full"].get(k) for x in valid if x["full"].get(k) is not None]
        return round(statistics.median(a),d) if a else None
    return {"activeStocks":len(valid),"trades":sum(x.get("trades",0) for x in valid),
      "median_totalReturnPct":med("totalReturnPct"),"median_annualizedReturnPct":med("annualizedReturnPct"),
      "median_maxDrawdownPct":med("maxDrawdownPct"),"median_sharpe":med("sharpe",3),
      "median_winRatePct":med("winRatePct"),"positiveStocks":sum(x["full"].get("totalReturnPct",0)>0 for x in valid)}

def main():
    stock=json.loads(STOCK_SRC.read_text(encoding="utf-8"))
    pool=json.loads(POOL_SRC.read_text(encoding="utf-8"))
    etf=json.loads(ETF_SRC.read_text(encoding="utf-8"))
    items=[x for x in stock.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    if len(items)!=88 or stock.get("ok") is not True or stock.get("poolCount")!=88 or stock.get("valid")!=88 or stock.get("fresh")!=88 or stock.get("cached",0)!=0 or stock.get("unavailable"):
        raise RuntimeError("88只股票全历史认证失败")
    if etf.get("ok") is not True or len(etf.get("items",[]))!=44 or etf.get("coverage",{}).get("valid")!=44 or etf.get("coverage",{}).get("total")!=44 or etf.get("unavailable") or stock.get("asOf")!=etf.get("asOf"):
        raise RuntimeError("44只ETF数据认证或日期一致性失败")
    names={x["code"]:x["name"] for x in pool.get("items",[])}
    universe={x["code"] for x in items}
    if TECH & DEFENSIVE or (TECH|DEFENSIVE)-universe: raise RuntimeError("板块分类有重复或代码不在正式池")
    unclassified=sorted(universe-TECH-DEFENSIVE)
    labels,market_audit=regimes(etf)
    filt=base.V20_FILTERS[V20_NAME]
    original_buy,original_sell=base.BUY_COST,base.SELL_COST
    buckets={(v,c):[] for v in VARIANTS for c in COSTS}
    stock_audit=[]
    for item in items:
        code=item["code"]; bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260:
            stock_audit.append({"code":code,"name":names.get(code),"status":"EXCLUDED","bars":len(bars)}); continue
        try:
            rows,_,_=study.build_rows(bars)
            buy,sell=base.build_trade_signals(rows)
            tech=code in TECH; defensive=code in DEFENSIVE
            regime_entries={"ROTATE_TECH_BULL_DEFENSIVE_BEAR":{},"V20_ALL":buy,"TECH_ONLY":buy if tech else {},"DEFENSIVE_ONLY":buy if defensive else {}}
            for day,entries in buy.items():
                date=engine.normalize_market_date(day); state=labels.get(date,"UNKNOWN")
                if state=="BULL" and tech: regime_entries["ROTATE_TECH_BULL_DEFENSIVE_BEAR"][day]=entries
                elif state=="BEAR" and defensive: regime_entries["ROTATE_TECH_BULL_DEFENSIVE_BEAR"][day]=entries
                elif state=="SIDEWAYS": regime_entries["ROTATE_TECH_BULL_DEFENSIVE_BEAR"][day]=entries
            usable=sum(1 for r in rows if labels.get(engine.normalize_market_date(r["date"])) in REGIMES)
            stock_audit.append({"code":code,"name":names.get(code),"status":"ELIGIBLE","sector":"TECH" if tech else ("DEFENSIVE" if defensive else "UNCLASSIFIED"),"bars":len(rows),"regimeOverlapDays":usable})
            for cost in COSTS:
                base.BUY_COST=original_buy*cost; base.SELL_COST=original_sell*cost
                for variant in VARIANTS:
                    sig=(regime_entries[variant],sell)
                    res=grid.simulate(rows,code,filt,sig,0,0,1)
                    buckets[(variant,cost)].append(res)
        except Exception as exc:
            stock_audit.append({"code":code,"name":names.get(code),"status":"ERROR","error":str(exc)})
    base.BUY_COST,base.SELL_COST=original_buy,original_sell
    results=[{"variant":v,"costMultiplier":c,"metrics":summary(buckets[(v,c)])} for v in VARIANTS for c in COSTS]
    eligible=sum(x["status"]=="ELIGIBLE" for x in stock_audit); errors=sum(x["status"]=="ERROR" for x in stock_audit)
    report={"version":"stock-sector-rotation-validation.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"dataAsOf":stock.get("asOf"),
      "universe":{"requested":88,"eligible":eligible,"errors":errors,"tech":len(TECH),"defensive":len(DEFENSIVE),"unclassified":len(unclassified),"unclassifiedCodes":unclassified},
      "marketRegimes":market_audit,
      "method":{"baseline":"Same V20 filter and MA10 entries/exits, all 88 stocks","rotation":"At each confirmed 588110 signal-date regime, permit only tech stocks in BULL, defensive stocks in BEAR, and all stocks in SIDEWAYS; positions already open continue under the unchanged exit rules.",
       "execution":"Daily close-confirmed V20 signal, next available open execution; existing simulator price-limit lock handling; no future regime labels used.",
       "costStress":"1.0x, 1.5x, 2.0x existing modeled buy/sell costs.",
       "sectorClassification":"Explicit ticker classification against the current 88-stock pool; telecom classified defensive; ambiguous remainder retained as unclassified and only eligible in SIDEWAYS for the rotation strategy.",
       "aggregation":"Cross-stock medians; per-stock normalized capital, not a pooled portfolio; results are research only.",
       "limitations":["User-selected universe survivorship bias remains.","The 588110 market regime history bounds the tested dates.","Modeled costs and market impact are approximations.","Sector labels are fixed classifications, not time-varying industry membership."]},
      "results":results,"stockAudit":stock_audit,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"universe":report["universe"],"marketRegimes":market_audit,"results":results},ensure_ascii=False),flush=True)
    if eligible<80 or errors: raise RuntimeError("必须至少80只股票成功且零数据计算错误")
if __name__=="__main__": main()
