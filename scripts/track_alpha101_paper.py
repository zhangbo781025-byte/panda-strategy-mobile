#!/usr/bin/env python3
"""Forward paper-tracking for the OHLCV-only WorldQuant Alpha101 #101 signal.
No orders are sent. Signals are generated after close, entered next open,
and measured at the fifth subsequent session close.
"""
import json, math
from pathlib import Path
import pandas as pd

DATA=Path("stock-pool-data.json")
LOG=Path("alpha101-paper-log.json")
TOP_K=6
HOLD_SESSIONS=5

def load():
    return json.loads(DATA.read_text(encoding="utf-8"))

def main():
    payload=load()
    items=[x for x in payload.get("items",[]) if x.get("type")=="stock"]
    if len(items)<50:
        raise RuntimeError(f"Insufficient stock universe: {len(items)}")
    bars_by_code={}
    date_counts={}
    for item in items:
        bars=sorted(item.get("history") or [],key=lambda x:str(x.get("date","")))
        bars_by_code[str(item["code"])]=(item,bars)
        for b in bars:
            date_counts[str(b.get("date",""))[:10]]=date_counts.get(str(b.get("date",""))[:10],0)+1
    calendar=sorted(d for d,n in date_counts.items() if n>=50)
    if len(calendar)<10:
        raise RuntimeError("Insufficient common trading calendar")
    current=calendar[-1]
    current_items=[]
    for code,(item,bars) in bars_by_code.items():
        match=next((b for b in reversed(bars) if str(b.get("date",""))[:10]==current),None)
        if not match:
            continue
        op=float(match.get("open") or 0); hi=float(match.get("high") or 0)
        lo=float(match.get("low") or 0); cl=float(match.get("close") or 0)
        if op<=0 or hi<=lo or cl<=0:
            continue
        score=(cl-op)/(hi-lo+0.001)
        current_items.append({"code":code,"name":item.get("name",""),"score":score,"close":cl})
    if len(current_items)<20:
        raise RuntimeError(f"Insufficient latest-date coverage {current}: {len(current_items)}")
    current_items.sort(key=lambda x:x["score"],reverse=True)
    if LOG.exists():
        log=json.loads(LOG.read_text(encoding="utf-8"))
    else:
        log={"version":"alpha101-paper-1.0","createdAt":pd.Timestamp.utcnow().isoformat(),"signals":[]}
    # Resolve earlier signals when the fifth-session close has arrived.
    for signal in log["signals"]:
        if signal.get("status")=="completed":
            continue
        sigdate=signal["signalDate"]
        for pick in signal["picks"]:
            if pick.get("status")=="completed":
                continue
            pair=bars_by_code.get(pick["code"])
            if not pair:
                continue
            _,bars=pair
            idx=next((i for i,b in enumerate(bars) if str(b.get("date",""))[:10]==sigdate),None)
            if idx is None or idx+HOLD_SESSIONS>=len(bars):
                continue
            entry=bars[idx+1]
            exitbar=bars[idx+HOLD_SESSIONS]
            entry_open=float(entry.get("open") or 0)
            exit_close=float(exitbar.get("close") or 0)
            if entry_open<=0 or exit_close<=0:
                continue
            gross=exit_close/entry_open-1
            net=(1-0.00125)*(1-0.00175)*(1+gross)-1
            pick.update({"status":"completed","entryDate":str(entry.get("date"))[:10],
                         "exitDate":str(exitbar.get("date"))[:10],
                         "entryOpen":entry_open,"exitClose":exit_close,
                         "grossReturnPct":gross*100,"netReturnPct":net*100})
        if signal["picks"] and all(p.get("status")=="completed" for p in signal["picks"]):
            signal["status"]="completed"
            signal["portfolioNetReturnPct"]=sum(p["netReturnPct"] for p in signal["picks"])/len(signal["picks"])
    existing={x["signalDate"] for x in log["signals"]}
    last_signal=log["signals"][-1]["signalDate"] if log["signals"] else None
    add_signal=False
    if current not in existing:
        if last_signal is None:
            add_signal=True
        else:
            try:
                gap=calendar.index(current)-calendar.index(last_signal)
                add_signal=gap>=HOLD_SESSIONS
            except ValueError:
                add_signal=True
    if add_signal:
        picks=[{**x,"status":"pending"} for x in current_items[:TOP_K]]
        log["signals"].append({"signalDate":current,"method":"Alpha101 #101 = (close-open)/(high-low+0.001)",
            "topK":TOP_K,"holdingSessions":HOLD_SESSIONS,"picks":picks,"status":"pending"})
    completed=[x for x in log["signals"] if x.get("status")=="completed"]
    rets=[float(x["portfolioNetReturnPct"])/100 for x in completed]
    equity=1.0
    peak=1.0
    maxdd=0.0
    for r in rets:
        equity*=1+r
        peak=max(peak,equity)
        maxdd=min(maxdd,equity/peak-1)
    log["lastUpdated"]=pd.Timestamp.utcnow().isoformat()
    log["latestMarketDate"]=current
    log["universeCount"]=len(current_items)
    log["summary"]={"completedCohorts":len(completed),"pendingCohorts":sum(x.get("status")!="completed" for x in log["signals"]),
        "completedTrades":sum(len(x["picks"]) for x in completed),
        "cumulativeNetReturnPct":(equity-1)*100,"maxDrawdownPct":maxdd*100,
        "positiveCohortsPct":sum(float(x["portfolioNetReturnPct"])>0 for x in completed)/len(completed)*100 if completed else None,
        "meanCohortReturnPct":sum(float(x["portfolioNetReturnPct"]) for x in completed)/len(completed) if completed else None}
    log["guardrails"]=["Paper tracking only; no real orders.","Top6 and 5-session horizon were selected after examining historical holdout results; this forward log is the first untouched prospective test.",
        "No strategy promotion before at least 30 completed non-overlapping cohorts and cost/liquidity review."]
    LOG.write_text(json.dumps(log,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"latestMarketDate":current,"signalAdded":add_signal,"summary":log["summary"]},ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
