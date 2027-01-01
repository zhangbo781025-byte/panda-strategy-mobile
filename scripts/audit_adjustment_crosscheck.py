#!/usr/bin/env python3
"""Independent BaoStock adjustment-factor cross-check (qfq/hfq/raw) for the new 100-stock pool."""
import json, math, time
from pathlib import Path
import baostock as bs
ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"independent-100-stock-data.json"
OUT=ROOT/"adjustment-crosscheck.json"
FIELDS="date,code,open,high,low,close,volume,amount,turn,pctChg"

def read_series(code,flag,start,end):
    full=("sh." if code.startswith(("6","9")) else "sz.")+code
    rs=bs.query_history_k_data_plus(full,FIELDS,start_date=start,end_date=end,frequency="d",adjustflag=str(flag))
    if rs.error_code!="0": raise RuntimeError(f"{full} adjustflag={flag}: {rs.error_msg}")
    rows=[]
    while rs.next():
        a=rs.get_row_data()
        try:
            rows.append({"date":a[0],"open":float(a[2]),"high":float(a[3]),"low":float(a[4]),"close":float(a[5]),"pctChg":float(a[9] or 0)})
        except (ValueError,IndexError): continue
    return {x["date"]:x for x in rows}

def ratio_stats(a,b):
    vals=[a[d]["close"]/b[d]["close"] for d in sorted(set(a)&set(b)) if b[d]["close"]>0]
    if not vals:return {"n":0,"relativeRangePct":None,"median":None}
    med=sorted(vals)[len(vals)//2]
    return {"n":len(vals),"relativeRangePct":round((max(vals)-min(vals))/med*100,5),"median":round(med,8)}

def main():
    data=json.loads(DATA.read_text(encoding="utf-8"))
    lg=bs.login()
    if lg.error_code!="0": raise RuntimeError("BaoStock login failed: "+lg.error_msg)
    results=[]; errors=[]
    try:
        for idx,item in enumerate(data["items"],1):
            code=str(item["code"]).zfill(6)
            bars=item.get("history") or []
            start=bars[0]["date"]; end=bars[-1]["date"]
            try:
                qfq=read_series(code,2,start,end)
                hfq=read_series(code,1,start,end)
                raw=read_series(code,3,start,end)
                common=set(qfq)&set(hfq)&set(raw)
                if len(common)<0.98*min(len(qfq),len(hfq),len(raw)):
                    raise RuntimeError(f"date alignment weak: qfq={len(qfq)} hfq={len(hfq)} raw={len(raw)} common={len(common)}")
                ratio=ratio_stats(qfq,hfq)
                factor=[]
                for d in sorted(common):
                    if raw[d]["close"]>0:
                        factor.append((d,qfq[d]["close"]/raw[d]["close"]))
                jumps=[]
                for (d0,v0),(d1,v1) in zip(factor,factor[1:]):
                    if v0 and abs(v1/v0-1)>0.0005:
                        jumps.append({"date":d1,"factorBefore":round(v0,8),"factorAfter":round(v1,8),"changePct":round((v1/v0-1)*100,4)})
                bad_ohlc=0
                for series in (qfq,hfq,raw):
                    for b in series.values():
                        if min(b[k] for k in ("open","high","low","close"))<=0 or b["high"]<max(b["open"],b["close"],b["low"]) or b["low"]>min(b["open"],b["close"],b["high"]):
                            bad_ohlc+=1
                # The qfq/hfq ratio should be constant over the common date range.
                passed=ratio["relativeRangePct"] is not None and ratio["relativeRangePct"]<=0.15 and bad_ohlc==0
                results.append({"code":code,"name":item.get("name"),"dates":{"stored":len(bars),"qfq":len(qfq),"hfq":len(hfq),"raw":len(raw),"common":len(common)},
                    "qfqHfqRatio":ratio,"qfqRawFactorChangeCount":len(jumps),"factorChanges":jumps[:30],
                    "invalidOHLCAcrossSeries":bad_ohlc,"adjustmentCrossCheck":"PASS" if passed else "REVIEW"})
            except Exception as exc:
                errors.append({"code":code,"error":str(exc)})
            if idx%10==0: print(f"cross-check progress {idx}/100",flush=True)
            time.sleep(0.03)
    finally: bs.logout()
    report={"version":"adjustment-crosscheck-v1","status":"AUDIT_ONLY","provider":"BaoStock adjustflag 2=qfq, 1=hfq, 3=raw",
      "checked":len(results),"errors":errors,"results":results,
      "summary":{"pass":sum(x["adjustmentCrossCheck"]=="PASS" for x in results),
        "review":sum(x["adjustmentCrossCheck"]=="REVIEW" for x in results),"errors":len(errors)},
      "limitations":["This independently re-queries all three BaoStock adjustment modes but is not a second-vendor verification.",
        "qfq/raw factor changes are flagged for corporate-action review, not treated as errors automatically.",
        "A stable qfq/hfq ratio checks internal adjustment consistency, not the correctness of every corporate-action cash/share amount."]}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"summary":report["summary"],"reviewCodes":[x["code"] for x in results if x["adjustmentCrossCheck"]!="PASS"],"errors":errors},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
