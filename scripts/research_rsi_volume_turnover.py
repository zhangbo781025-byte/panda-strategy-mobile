#!/usr/bin/env python3
"""Low RSI + volume/turnover expansion entry event study."""
import datetime as dt, json, statistics
from pathlib import Path
import research_indicator_regimes as ind
import research_strategy_families as engine
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"rsi_volume_turnover-buy-research.json"
BUY_COST=0.00225
SELL_COST=0.00275
RSI_LEVELS=(20,25,30,35,40)
EXPANSION_LEVELS=(1.2,1.5,1.8,2.0,2.5,3.0)
HORIZONS=(1,3,5,10,20)
def summarize(xs):
    if not xs: return {"samples":0}
    wins=[x for x in xs if x>0]; losses=[x for x in xs if x<0]; z=sorted(xs)
    q=lambda p:z[min(len(z)-1,max(0,int((len(z)-1)*p)))]
    return {"samples":len(xs),"meanReturnPct":round(statistics.mean(xs),3),
      "medianReturnPct":round(statistics.median(xs),3),"winRatePct":round(len(wins)/len(xs)*100,2),
      "profitFactor":round(sum(wins)/abs(sum(losses)),3) if losses else (99 if wins else None),
      "p05ReturnPct":round(q(.05),3),"p95ReturnPct":round(q(.95),3),
      "bestReturnPct":round(max(xs),3),"worstReturnPct":round(min(xs),3)}
def main():
    stock=json.loads((ROOT/"stock-pool-data.json").read_text(encoding="utf-8"))
    items,audit=engine.prepare_stock_research_universe(stock)
    if not audit.get("passed") or len(items)<50: raise RuntimeError("Universe gate failed: "+json.dumps(audit,ensure_ascii=False))
    market=stock.get("marketVane") or []
    broad_code,broad,broad_source=engine.fetch_broad_market_index([x.get("date") for x in market])
    regimes=ind.market_regimes(broad)
    samples={}; valid_turnover=total_bars=eligible_rows=0
    for item in items:
      rows,tv,tt=ind.build_features(item.get("history") or [])
      valid_turnover+=tv; total_bars+=tt
      for i in range(len(rows)-1):
        x=rows[i]; rsi=x.get("rsi14"); vr=x.get("volume_ratio20"); tr=x.get("turnover_ratio20")
        if rsi is None or vr is None or tr is None: continue
        entrybar=rows[i+1]["bar"]; entry=float(entrybar.get("open") or rows[i+1]["close"])
        if entry<=0 or entry>=float(x["close"])*1.095: continue
        eligible_rows+=1
        for rl in RSI_LEVELS:
          for ex in EXPANSION_LEVELS:
            flags={"rsi_only":rsi<=rl,"rsi_volume":rsi<=rl and vr>=ex,
              "rsi_turnover":rsi<=rl and tr>=ex,
              "rsi_volume_turnover":rsi<=rl and vr>=ex and tr>=ex,
              "rsi_either_expansion":rsi<=rl and (vr>=ex or tr>=ex)}
            for name,ok in flags.items():
              if not ok: continue
              key=f"{name}|rsi<={rl}|ratio>={ex}"
              rec=samples.setdefault(key,{"events":[],"lastIndex":{}})
              for h in HORIZONS:
                j=i+h
                if j>=len(rows): continue
                ret=((float(rows[j]["close"])/entry)*(1-BUY_COST)*(1-SELL_COST)-1)*100
                rec["events"].append({"h":h,"ret":ret,"code":item["code"],"i":i,"regime":regimes.get(x["date"],"unknown")})
    if total_bars and valid_turnover/total_bars<.95: raise RuntimeError(f"Turnover coverage below 95%: {valid_turnover}/{total_bars}")
    results={}; ranking=[]
    for key,rec in samples.items():
      results[key]={"raw":{},"deduplicated5Sessions":{},"byRegime":{}}
      for h in HORIZONS:
        raw=[e["ret"] for e in rec["events"] if e["h"]==h]
        dedup=[]; last={}
        for e in rec["events"]:
          if e["h"]==h and e["i"]-last.get(e["code"],-999)>=5:
            dedup.append(e["ret"]); last[e["code"]]=e["i"]
        results[key]["raw"][str(h)]=summarize(raw)
        results[key]["deduplicated5Sessions"][str(h)]=summarize(dedup)
        for rg in ("bull","bear","sideways","unknown"):
          xs=[e["ret"] for e in rec["events"] if e["h"]==h and e["regime"]==rg]
          results[key]["byRegime"].setdefault(rg,{})[str(h)]=summarize(xs)
      s=results[key]["deduplicated5Sessions"]["5"]
      if s.get("samples",0)>=100: ranking.append({"setup":key,**s})
    ranking.sort(key=lambda x:(x["meanReturnPct"],x["winRatePct"],x["profitFactor"] or 0),reverse=True)
    report={"version":"rsi-volume-turnover-event-study.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":audit.get("targetDate"),"universeAudit":audit,"marketIndex":{"code":broad_code,"source":broad_source},
      "method":{"signal":"RSI at close; volume/turnover today divided by preceding 20-session average; next-session-open entry",
        "execution":"net forward close returns after assumed 0.225% entry and 0.275% exit cost",
        "horizons":"1,3,5,10,20 sessions after entry","deduplication":"ranking suppresses same-stock signals within five signal sessions",
        "regime":"signal-date broad-index regime; point-in-time"},
      "thresholds":{"rsi":list(RSI_LEVELS),"expansionRatios":list(EXPANSION_LEVELS),"horizons":list(HORIZONS)},
      "coverage":{"eligibleStocks":len(items),"eligibleRows":eligible_rows,"turnoverValidBars":valid_turnover,
        "totalBars":total_bars,"turnoverCoveragePct":round(valid_turnover/total_bars*100,2) if total_bars else 0},
      "rankingBy5SessionMean":ranking[:100],"results":results,
      "limitations":["Event-study is not a capital-constrained portfolio backtest.",
        "Surviving-stock universe only; historical delisted/ST constituents are absent.",
        "Forward horizons overlap; five-session signal de-duplication reduces but does not eliminate dependence.",
        "No stop-loss or indicator exit is used here; exit timing must be researched separately.",
        "All candidates require time-ordered walk-forward and portfolio validation."],"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"coverage":report["coverage"],"top5":ranking[:5],"candidateCount":len(results)},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
