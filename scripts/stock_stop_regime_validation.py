#!/usr/bin/env python3
"""Entry-regime grouped stop robustness test for the certified 88-stock universe."""
import datetime as dt, json, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
import stock_stop_grid_walkforward as grid

ROOT=Path(__file__).resolve().parents[1]
STOCK_SRC=ROOT/"stock-pool-data.json"
ETF_SRC=ROOT/"recommendations.json"
OUT=ROOT/"stock-stop-regime-validation.json"
V20_NAME="V20_R01_T01_W01_S0.40"
CANDIDATES=[
 {"id":"NO_STOP","initial":0.0,"trailing":0.0},
 {"id":"I2.5_T0","initial":2.5,"trailing":0.0},
 {"id":"I3_T0","initial":3.0,"trailing":0.0},
 {"id":"I5_T6","initial":5.0,"trailing":6.0},
 {"id":"I0_T6","initial":0.0,"trailing":6.0},
 {"id":"I0_T8","initial":0.0,"trailing":8.0},
 {"id":"I2_T5","initial":2.0,"trailing":5.0},
 {"id":"I3.5_T8","initial":3.5,"trailing":8.0},
 {"id":"I2.5_T6","initial":2.5,"trailing":6.0},
]
COSTS=(1.0,1.5,2.0)
REGIMES=("BULL","BEAR","SIDEWAYS")

def median_summary(results):
    valid=[x for x in results if x and x.get("trades",0)>0 and x.get("full")]
    fields=("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct","profitFactor")
    out={"activeStocks":len(valid),"trades":sum(x.get("trades",0) for x in valid)}
    for field in fields:
        vals=[x["full"].get(field) for x in valid if x["full"].get(field) is not None]
        out["median_"+field]=round(statistics.median(vals),3 if field in ("sharpe","profitFactor") else 2) if vals else None
    out["positiveStocks"]=sum(1 for x in valid if (x["full"].get("totalReturnPct") or 0)>0)
    return out

def market_regimes(etf):
    items=etf.get("items",[])
    vane=next((x for x in items if str(x.get("code"))=="588110"),None)
    if not vane or vane.get("adjustment")!="前复权" or vane.get("historyCoverage")!="Baostock ETF全历史":
        raise RuntimeError("588110 前复权全历史不存在")
    bars=sorted(vane.get("history",[]),key=lambda x:engine.normalize_market_date(x.get("date")))
    if len(bars)<260: raise RuntimeError("588110历史样本不足260根")
    closes=[float(x["close"]) for x in bars]
    raw=[]
    for i,bar in enumerate(bars):
        if i<19: raw.append("UNKNOWN"); continue
        ma10=sum(closes[i-9:i+1])/10
        ma20=sum(closes[i-19:i+1])/20
        if closes[i]>ma10 and ma10>ma20: raw.append("BULL")
        elif closes[i]<ma10 and ma10<ma20: raw.append("BEAR")
        else: raw.append("SIDEWAYS")
    labels={}
    for i,bar in enumerate(bars):
        state=raw[i]
        # Require two consecutive daily classifications; transition days are sideways.
        if state in ("BULL","BEAR") and (i==0 or raw[i-1]!=state):
            state="SIDEWAYS"
        if state=="UNKNOWN": continue
        labels[engine.normalize_market_date(bar["date"])]=state
    counts={s:sum(v==s for v in labels.values()) for s in REGIMES}
    return labels,{"source":"588110 科创成长ETF广发","adjustment":"前复权","bars":len(bars),
      "start":bars[0]["date"],"end":bars[-1]["date"],"classification":"收盘价与MA10/MA20排列；连续两日确认；转换首日归入震荡",
      "counts":counts}

def main():
    stock=json.loads(STOCK_SRC.read_text(encoding="utf-8"))
    etf=json.loads(ETF_SRC.read_text(encoding="utf-8"))
    items=[x for x in stock.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    if len(items)!=88 or stock.get("ok") is not True or stock.get("poolCount")!=88 or stock.get("valid")!=88 or stock.get("fresh")!=88 or stock.get("cached",0)!=0 or stock.get("unavailable"):
        raise RuntimeError("88-stock fresh full-history certification failed")
    if etf.get("ok") is not True or len(etf.get("items",[]))!=44 or etf.get("coverage",{}).get("valid")!=44 or etf.get("coverage",{}).get("total")!=44 or etf.get("unavailable"):
        raise RuntimeError("44-ETF data certification failed")
    if stock.get("asOf")!=etf.get("asOf"): raise RuntimeError("Stock/ETF asOf mismatch")
    regime_by_date,market_audit=market_regimes(etf)
    filt=base.V20_FILTERS[V20_NAME]
    original_buy,original_sell=base.BUY_COST,base.SELL_COST
    buckets={(cost,reg,cand["id"]):[] for cost in COSTS for reg in REGIMES for cand in CANDIDATES}
    audits=[]
    for item in items:
        code=str(item["code"])
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260:
            audits.append({"code":code,"status":"EXCLUDED","bars":len(bars)})
            continue
        try:
            rows,_,_=study.build_rows(bars)
            signals=base.build_trade_signals(rows)
            buy_exec,sell_exec=signals
            date_labels={engine.normalize_market_date(r["date"]):regime_by_date.get(engine.normalize_market_date(r["date"]),"UNKNOWN") for r in rows}
            overlap=sum(v!="UNKNOWN" for v in date_labels.values())
            stock_counts={reg:sum(v==reg for v in date_labels.values()) for reg in REGIMES}
            if overlap<260:
                audits.append({"code":code,"status":"EXCLUDED_NO_MARKET_OVERLAP","bars":len(rows),"overlapDays":overlap})
                continue
            audits.append({"code":code,"status":"ELIGIBLE","bars":len(rows),"marketOverlapDays":overlap,"regimeDays":stock_counts})
            for reg in REGIMES:
                filtered_buy={day:entries for day,entries in buy_exec.items() if date_labels.get(engine.normalize_market_date(day))==reg}
                regime_signals=(filtered_buy,sell_exec)
                for cost in COSTS:
                    base.BUY_COST=original_buy*cost
                    base.SELL_COST=original_sell*cost
                    for cand in CANDIDATES:
                        result=grid.simulate(rows,code,filt,regime_signals,cand["initial"],cand["trailing"],1)
                        buckets[(cost,reg,cand["id"])].append(result)
        except Exception as exc:
            audits.append({"code":code,"status":"ERROR","error":str(exc)})
    base.BUY_COST,base.SELL_COST=original_buy,original_sell
    results=[]
    for cost in COSTS:
        for reg in REGIMES:
            for cand in CANDIDATES:
                results.append({"costMultiplier":cost,"entryRegime":reg,"candidate":cand["id"],
                    "metrics":median_summary(buckets[(cost,reg,cand["id"])])})
    eligible=sum(x["status"]=="ELIGIBLE" for x in audits)
    errors=sum(x["status"]=="ERROR" for x in audits)
    report={"version":"stock-stop-regime-validation.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":stock.get("asOf"),"universe":{"requested":88,"eligible":eligible,"excluded":sum(x["status"]!="ELIGIBLE" and x["status"]!="ERROR" for x in audits),"errors":errors},
      "marketRegimes":market_audit,
      "method":{"strategy":"V20_R01_T01_W01_S0.40; confirmed MA10 entries and normal MA10 exits unchanged",
       "entryGrouping":"Only entries whose signal date is classified in the named 588110 market regime are allowed; open positions continue under the same exit/stop rules across later regime changes.",
       "regimeDefinition":"588110 前复权日线；BULL=收盘>MA10且MA10>MA20；BEAR=收盘<MA10且MA10<MA20；otherwise SIDEWAYS. Require two consecutive raw classifications; first transition day is SIDEWAYS. All labels use information available on that close.",
       "costStress":"Buy/sell modeled friction at 1.0x, 1.5x, 2.0x.",
       "execution":"Close-confirmed stop, next available open execution, limit-down lock handling retained.",
       "aggregation":"Cross-stock medians; each stock starts with normalized capital 1.0. Regime groups classify entry signal date, not exit date.",
       "limitations":["588110 regime history begins 2023-08-31; earlier stock history is outside the regime test.","Survivorship bias remains in the user-selected 88-stock universe.","Execution costs and market impact are modeled approximations.","Regime grouping is observational; it does not prove regime forecasts are tradable."]},
      "results":results,"stockAudit":audits,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"universe":report["universe"],"marketRegimes":market_audit,"results":results},ensure_ascii=False),flush=True)
    if eligible<50 or errors: raise RuntimeError("Regime validation gate failed: require >=50 eligible stocks and zero errors")

if __name__=="__main__": main()
