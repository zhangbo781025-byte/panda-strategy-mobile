#!/usr/bin/env python3
"""Prospective paper tracker for the residual-momentum 5-day candidate. No orders."""
import datetime as dt
import json
from pathlib import Path
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"stock-pool-data.json"
LOG=ROOT/"residual-paper-log.json"
TOP_K=4
HOLD_SESSIONS=5
STOP_PCT=0.06
RISK_BUDGET=0.006
POSITION_WEIGHT=RISK_BUDGET/STOP_PCT
MAX_POSITIONS=4
BUY_FEE=engine.BUY_FEE
SELL_FEE=engine.SELL_FEE_STOCK

def attach_broad(market_bars,broad_bars):
    market=engine.make_market_features(market_bars)
    broad=engine.make_market_features(broad_bars)
    for day,m in market.items():
        b=broad.get(day)
        if b:
            m["broad_close"]=b["close"]; m["broad_ma20"]=b["ma20"]; m["broad_ma60"]=b["ma60"]
            m["broad_ma20_rising"]=b["ma20_rising"]; m["broad_above20x2"]=b["above20x2"]
            m["broad_below20x2"]=b["below20x2"]; m["broad_r5"]=b["r5"]
            m["broad_r20"]=b["r20"]; m["broad_r60"]=b["r60"]
    return market

def finish_pick(pick,day,price,reason):
    entry=float(pick["entryOpen"])
    net=(1-BUY_FEE)*(1-SELL_FEE)*(float(price)/entry)-1
    pick.update({"status":"completed","exitDate":day,"exitPrice":float(price),
      "exitReason":reason,"grossReturnPct":(float(price)/entry-1)*100,
      "netReturnPct":net*100,"lastProcessedDate":day})

def process_pick(pick,features):
    code=pick["code"]
    rows=features.get(code) or {}
    dates=sorted(rows)
    if pick.get("status")=="pending_entry":
        entry_day=next((d for d in dates if d>pick["signalDate"] and float((rows[d].get("bar") or {}).get("open") or 0)>0 and float((rows[d].get("bar") or {}).get("volume") or 0)>0),None)
        if not entry_day:
            return
        bar=rows[entry_day]["bar"]; op=float(bar["open"])
        pick.update({"status":"holding","entryDate":entry_day,"entryOpen":op,"peak":op,
          "holdSessions":0,"lastProcessedDate":entry_day,"pendingExit":False})
    if pick.get("status")!="holding":
        return
    for day in dates:
        if day<=pick.get("lastProcessedDate",pick["entryDate"]):
            continue
        f=rows[day]; bar=f.get("bar") or {}
        op=float(bar.get("open") or 0); low=float(bar.get("low") or 0); close=float(bar.get("close") or 0)
        if op<=0 or low<=0 or close<=0:
            continue
        if pick.get("pendingExit"):
            finish_pick(pick,day,op,pick.get("pendingExitReason","scheduled_exit"))
            return
        stop=max(float(pick["entryOpen"])*(1-STOP_PCT),float(pick["peak"])*(1-STOP_PCT))
        if op<=stop:
            finish_pick(pick,day,op,"trailing_stop_gap")
            return
        if low<=stop:
            finish_pick(pick,day,stop,"trailing_stop")
            return
        pick["holdSessions"]=int(pick.get("holdSessions",0))+1
        pick["peak"]=max(float(pick["peak"]),close)
        prev=f.get("prev") or {}
        prev_day=engine.normalize_market_date(prev.get("date"))
        prevf=rows.get(prev_day) if prev_day else None
        ma_exit=bool(f.get("ma10") and prevf and prevf.get("ma10") and close<float(f["ma10"]) and float(f.get("prev_close") or 0)<float(prevf["ma10"]))
        if int(pick["holdSessions"])>=HOLD_SESSIONS:
            pick["pendingExit"]=True; pick["pendingExitReason"]="max_hold"
        elif ma_exit:
            pick["pendingExit"]=True; pick["pendingExitReason"]="ma10_break"
        pick["lastProcessedDate"]=day

def main():
    payload=json.loads(DATA.read_text(encoding="utf-8"))
    items=[x for x in (payload.get("items") or []) if x.get("type")=="stock"]
    market_bars=payload.get("marketVane") or []
    if len(items)<50 or len(market_bars)<100:
        raise RuntimeError("Insufficient current stock or 588110 history")
    broad_code,broad_bars,broad_source=engine.fetch_broad_market_index([x.get("date") for x in market_bars])
    market=attach_broad(market_bars,broad_bars)
    features=engine.make_features(items)
    names={str(x.get("code")):x.get("name","") for x in items}
    calendar=sorted(market)
    if not calendar: raise RuntimeError("No market calendar")
    current=calendar[-1]; m=market[current]
    if LOG.exists(): log=json.loads(LOG.read_text(encoding="utf-8"))
    else: log={"version":"residual-paper-1.0","createdAt":dt.datetime.now(dt.timezone.utc).isoformat(),"signals":[]}
    # Process every existing paper position using newly available bars only.
    for signal in log["signals"]:
        if signal.get("status")=="completed": continue
        for pick in signal.get("picks",[]):
            if pick.get("status")!="completed":
                process_pick(pick,features)
        picks=signal.get("picks") or []
        if picks and all(x.get("status")=="completed" for x in picks):
            signal["status"]="completed"
            signal["portfolioNetReturnPct"]=sum(POSITION_WEIGHT*float(x["netReturnPct"]) for x in picks)
    existing={x["signalDate"] for x in log["signals"]}
    last_signal=log["signals"][-1]["signalDate"] if log["signals"] else None
    no_active=all(x.get("status")=="completed" for x in log["signals"])
    gap_ok=False
    if last_signal is None: gap_ok=True
    elif last_signal in calendar and current in calendar:
        gap_ok=(calendar.index(current)-calendar.index(last_signal))>=HOLD_SESSIONS+1
    candidates=[]
    for code,rows in features.items():
        f=rows.get(current)
        score=engine.signal_score(f,"residual",m,80,-40)
        if score is None: continue
        bar=(f or {}).get("bar") or {}
        if float(bar.get("open") or 0)<=0 or float(bar.get("close") or 0)<=0:
            continue
        candidates.append({"code":code,"name":names.get(code,""),"score":float(score),
          "signalClose":float(f["close"]),"signalDate":current,"status":"pending_entry"})
    candidates.sort(key=lambda x:x["score"],reverse=True)
    market_gate=engine.market_allowed(m,"ma20")
    log["lastScan"]={"date":current,"marketClose":m.get("close"),"marketMA20":m.get("ma20"),
      "marketAboveMA20TwoDays":bool(m.get("above20x2")),"marketGatePassed":market_gate,
      "eligibleCandidateCount":len(candidates),
      "topCandidates":[{"code":x["code"],"name":x["name"],"score":x["score"]} for x in candidates[:TOP_K]]}
    signal_added=False
    if current not in existing and no_active and gap_ok and market_gate:
        picks=candidates[:TOP_K]
        if picks:
            log["signals"].append({"signalDate":current,"method":"residual momentum: 55% excess20 + 45% excess60",
              "benchmarkIndex":broad_code,"benchmarkSource":broad_source,"marketFilter":"588110 above MA20 for two sessions",
              "topK":TOP_K,"holdingSessions":HOLD_SESSIONS,"stopPct":STOP_PCT*100,
              "riskBudgetPct":RISK_BUDGET*100,"positionWeightPct":POSITION_WEIGHT*100,
              "picks":picks,"status":"pending"})
            signal_added=True
    completed=[x for x in log["signals"] if x.get("status")=="completed"]
    cohort_returns=[float(x["portfolioNetReturnPct"])/100 for x in completed]
    equity=1.0; peak=1.0; maxdd=0.0
    for ret in cohort_returns:
        equity*=1+ret; peak=max(peak,equity); maxdd=min(maxdd,equity/peak-1)
    log["lastUpdated"]=dt.datetime.now(dt.timezone.utc).isoformat()
    log["latestMarketDate"]=current; log["universeCount"]=len(items)
    log["summary"]={"completedCohorts":len(completed),"pendingCohorts":sum(x.get("status")!="completed" for x in log["signals"]),
      "completedPicks":sum(len(x["picks"]) for x in completed),"cumulativeNetReturnPct":(equity-1)*100,
      "maxDrawdownPct":maxdd*100,"positiveCohortsPct":sum(x["portfolioNetReturnPct"]>0 for x in completed)/len(completed)*100 if completed else None}
    log["guardrails"]=["Paper tracking only; no real orders.","Signal after close, next available trading-day open entry; T+1 stop/exit; next-open execution for MA10/max-hold exits.",
      "0.6% risk budget, 6% trailing stop, approximately 10% capital allocation per position, maximum four positions.",
      "No strategy promotion before at least 30 completed non-overlapping cohorts and full-market point-in-time data audit."]
    LOG.write_text(json.dumps(log,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"latestMarketDate":current,"signalAdded":signal_added,"lastScan":log.get("lastScan"),
      "signalCount":len(log["signals"]),"summary":log["summary"]},ensure_ascii=False,indent=2))

if __name__=="__main__": main()
