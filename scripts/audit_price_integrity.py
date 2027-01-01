#!/usr/bin/env python3
"""Price-integrity audit for the frozen Round-12 reference and independent 100-stock data."""
import json, math, statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES={
 "independent100": ROOT/"independent-100-stock-data.json",
 "legacy": ROOT/"stock-pool-data.json",
 "pool100": ROOT/"independent-100-stock-pool.json",
 "poolLegacy": ROOT/"stock-pool.json",
 "etf": ROOT/"recommendations.json",
}
OUT=ROOT/"price-integrity-audit.json"

def f(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError): return None

def audit_dataset(name, doc, benchmark_dates):
    items=doc.get("items",[])
    stock_items=[x for x in items if x.get("type")=="stock" or "history" in x]
    rows=[]; all_codes=set(); aggregate={"stocks":0,"bars":0,"duplicateDates":0,"invalidOHLC":0,
      "nonPositiveOHLC":0,"largeDailyMovesOver20Pct":0,"pctChgMismatchOver3pp":0,
      "benchmarkDateGaps":0,"notForwardAdjusted":0}
    for item in stock_items:
        code=str(item.get("code","")).zfill(6)
        if not code.strip("0"): continue
        all_codes.add(code); bars=sorted(item.get("history") or [],key=lambda x:str(x.get("date","")))
        dates=[str(x.get("date","")) for x in bars]
        dup=len(dates)-len(set(dates))
        large=[]; mismatch=[]; invalid=0; nonpos=0
        for i,b in enumerate(bars):
            op,hi,lo,cl=[f(b.get(k)) for k in ("open","high","low","close")]
            if None in (op,hi,lo,cl) or min(op,hi,lo,cl)<=0:
                nonpos+=1; continue
            if hi+1e-8<max(op,cl,lo) or lo-1e-8>min(op,cl,hi): invalid+=1
            if i:
                prev=f(bars[i-1].get("close"))
                if prev and prev>0:
                    ret=(cl/prev-1)*100
                    pct=f(b.get("pctChg"))
                    if abs(ret)>20: large.append({"date":dates[i],"adjustedCloseReturnPct":round(ret,3),"pctChg":pct})
                    if pct is not None and abs(ret-pct)>3:
                        mismatch.append({"date":dates[i],"adjustedCloseReturnPct":round(ret,3),"pctChg":round(pct,3),"differencePp":round(ret-pct,3)})
        bset=set(dates)
        gaps=[d for d in benchmark_dates if dates and dates[0]<=d<=dates[-1] and d not in bset]
        adjustment=item.get("adjustment")
        aggregate["stocks"]+=1; aggregate["bars"]+=len(bars); aggregate["duplicateDates"]+=dup
        aggregate["invalidOHLC"]+=invalid; aggregate["nonPositiveOHLC"]+=nonpos
        aggregate["largeDailyMovesOver20Pct"]+=len(large); aggregate["pctChgMismatchOver3pp"]+=len(mismatch)
        aggregate["benchmarkDateGaps"]+=len(gaps)
        if adjustment!="前复权": aggregate["notForwardAdjusted"]+=1
        rows.append({"code":code,"name":item.get("name"),"sleeve":item.get("sleeve") or item.get("pool"),
          "adjustment":adjustment,"bars":len(bars),"start":dates[0] if dates else None,"end":dates[-1] if dates else None,
          "duplicateDates":dup,"invalidOHLC":invalid,"nonPositiveOHLC":nonpos,
          "benchmarkDateGaps":len(gaps),"largeDailyMovesOver20Pct":large[:12],
          "pctChgMismatchOver3pp":mismatch[:12],
          "topMismatchCount":len(mismatch),"dataStatus":item.get("dataStatus")})
    rows.sort(key=lambda x:(x["topMismatchCount"],x["benchmarkDateGaps"],x["largeDailyMovesOver20Pct"] and len(x["largeDailyMovesOver20Pct"])),reverse=True)
    return {"dataset":name,"aggregate":aggregate,"stocks":rows,"codes":sorted(all_codes)}

def main():
    data100=json.loads(FILES["independent100"].read_text(encoding="utf-8"))
    legacy=json.loads(FILES["legacy"].read_text(encoding="utf-8"))
    pool100=json.loads(FILES["pool100"].read_text(encoding="utf-8"))
    poolold=json.loads(FILES["poolLegacy"].read_text(encoding="utf-8"))
    etf=json.loads(FILES["etf"].read_text(encoding="utf-8"))
    vane=next((x for x in etf.get("items",[]) if str(x.get("code"))=="588110"),None)
    benchmark_dates=sorted({str(x["date"]) for x in (vane or {}).get("history",[]) if x.get("date")})
    a100=audit_dataset("independent100",data100,benchmark_dates)
    aold=audit_dataset("legacy",legacy,benchmark_dates)
    overlap=sorted(set(a100["codes"])&set(aold["codes"]))
    p100={str(x["code"]).zfill(6) for x in pool100.get("items",[])}
    pold={str(x["code"]).zfill(6) for x in poolold.get("items",[])}
    report={"version":"price-integrity-audit-v1","status":"AUDIT_ONLY",
      "asOf":data100.get("asOf"),"benchmark":"588110 trading dates (proxy calendar; not an exchange master calendar)",
      "poolMembership":{"independent100":len(p100),"legacyPool":len(pold),"overlap":len(p100&pold),
        "dataOverlap":len(overlap),"independent100MissingData":len(p100-set(a100["codes"])),
        "legacyPoolMissingData":len(pold-set(aold["codes"]))},
      "independent100":a100,"legacy":aold,
      "limitations":["This pass checks internal consistency only; it does not prove Baostock adjustment correctness.",
        "pctChg may use the provider's unadjusted reference-price convention; mismatches identify dates requiring raw/adjusted dual-fetch verification, not automatic bad bars.",
        "Large price moves are flagged, never automatically deleted; corporate actions, genuine limit moves and special listing rules require event-level confirmation.",
        "Missing benchmark sessions may be suspensions or data gaps; this dataset alone cannot distinguish them.",
        "588110 is an ETF calendar proxy, not the official complete exchange trading calendar."]}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for key in ("independent100","legacy"):
        x=report[key]["aggregate"]
        print(json.dumps({"dataset":key,**x},ensure_ascii=False))
    print(json.dumps({"poolMembership":report["poolMembership"],"report":OUT.name},ensure_ascii=False))
if __name__=="__main__": main()
