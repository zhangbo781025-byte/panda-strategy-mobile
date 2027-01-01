#!/usr/bin/env python3
"""Efficient independent adjustment cross-check using cached qfq/raw plus BaoStock hfq/factors."""
import json, time
from pathlib import Path
import baostock as bs

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"independent-100-stock-data.json"
RAW=ROOT/"independent-100-stock-raw-audit.json"
OUT=ROOT/"adjustment-crosscheck.json"

def series_from_rows(rows):
    out={}
    for x in rows:
        try:
            d=str(x["date"])
            out[d]={"open":float(x["open"]),"high":float(x["high"]),
                    "low":float(x["low"]),"close":float(x["close"])}
        except (KeyError,TypeError,ValueError):
            continue
    return out

def fetch_hfq(code,start,end):
    full=("sh." if code.startswith(("6","9")) else "sz.")+code
    rs=bs.query_history_k_data_plus(full,
        "date,open,high,low,close",start_date=start,end_date=end,
        frequency="d",adjustflag="1")
    if rs.error_code!="0":
        raise RuntimeError(f"{full} hfq: {rs.error_msg}")
    out={}
    while rs.next():
        a=rs.get_row_data()
        try:
            out[a[0]]={"open":float(a[1]),"high":float(a[2]),
                       "low":float(a[3]),"close":float(a[4])}
        except (ValueError,IndexError):
            continue
    return out

def read_factors(code,start,end):
    full=("sh." if code.startswith(("6","9")) else "sz.")+code
    rs=bs.query_adjust_factor(code=full,start_date=start,end_date=end)
    if rs.error_code!="0":
        raise RuntimeError(f"{full} adjust factors: {rs.error_msg}")
    out=[]
    while rs.next():
        row=dict(zip(rs.fields,rs.get_row_data()))
        try:
            out.append({"date":row["dividOperateDate"],
              "foreAdjustFactor":float(row["foreAdjustFactor"]),
              "backAdjustFactor":float(row["backAdjustFactor"]),
              "adjustFactor":float(row["adjustFactor"])})
        except (KeyError,TypeError,ValueError):
            continue
    return out

def ratio_stats(a,b):
    vals=[a[d]["close"]/b[d]["close"] for d in sorted(set(a)&set(b))
          if b[d]["close"]>0]
    if not vals:
        return {"n":0,"relativeRangePct":None,"median":None,"maxDeviationPct":None}
    s=sorted(vals); med=s[len(s)//2]
    return {"n":len(vals),"relativeRangePct":round((max(vals)-min(vals))/med*100,5),
      "median":round(med,8),
      "maxDeviationPct":round(max(abs(x/med-1) for x in vals)*100,5)}

def main():
    data=json.loads(DATA.read_text(encoding="utf-8"))
    raw=json.loads(RAW.read_text(encoding="utf-8"))
    raw_by_code={str(x["code"]).zfill(6):x for x in raw["stocks"]}
    if len(data.get("items",[]))!=100 or len(raw_by_code)!=100:
        raise RuntimeError("Need exactly 100 cached qfq and raw histories")
    lg=bs.login()
    if lg.error_code!="0":
        raise RuntimeError("BaoStock login failed: "+lg.error_msg)
    results=[]; errors=[]
    try:
        for idx,item in enumerate(data["items"],1):
            code=str(item["code"]).zfill(6)
            try:
                # Reuse already independently fetched qfq and raw histories:
                # do not waste 200 API calls fetching identical datasets again.
                qfq=series_from_rows(item.get("history",[]))
                raw_item=raw_by_code[code]
                raw_series=series_from_rows(raw_item.get("rawHistory",[]))
                common_dates=sorted(set(qfq)&set(raw_series))
                if len(common_dates)<260:
                    raise RuntimeError(f"cached qfq/raw overlap too small: {len(common_dates)}")
                start=common_dates[0]; end=common_dates[-1]
                hfq=fetch_hfq(code,start,end)
                factor_events=read_factors(code,start,end)
                common=set(qfq)&set(hfq)&set(raw_series)
                if len(common)<0.98*min(len(qfq),len(hfq),len(raw_series)):
                    raise RuntimeError(f"date alignment weak: qfq={len(qfq)} hfq={len(hfq)} raw={len(raw_series)} common={len(common)}")
                ratio=ratio_stats(qfq,hfq)
                event_dates={x["date"] for x in factor_events}
                factors=[]
                for d in sorted(common):
                    if raw_series[d]["close"]>0:
                        factors.append((d,qfq[d]["close"]/raw_series[d]["close"]))
                jumps=[]
                for (d0,v0),(d1,v1) in zip(factors,factors[1:]):
                    if v0 and abs(v1/v0-1)>0.0005:
                        jumps.append({"date":d1,"factorBefore":round(v0,8),
                          "factorAfter":round(v1,8),
                          "changePct":round((v1/v0-1)*100,4)})
                matched=[x for x in jumps if x["date"] in event_dates]
                unmatched=[x for x in jumps if x["date"] not in event_dates]
                bad=0
                for series in (qfq,hfq,raw_series):
                    for b in series.values():
                        if (min(b[k] for k in ("open","high","low","close"))<=0 or
                          b["high"]<max(b["open"],b["close"],b["low"]) or
                          b["low"]>min(b["open"],b["close"],b["high"])):
                            bad+=1
                passed=(ratio["relativeRangePct"] is not None and
                  ratio["relativeRangePct"]<=0.15 and bad==0 and not unmatched)
                results.append({"code":code,"name":item.get("name"),
                  "dates":{"storedQfq":len(qfq),"hfq":len(hfq),"storedRaw":len(raw_series),"common":len(common)},
                  "qfqHfqRatio":ratio,"factorEventCount":len(factor_events),
                  "qfqRawFactorChangeCount":len(jumps),
                  "factorEventMatchedJumpCount":len(matched),
                  "unmatchedFactorJumps":unmatched[:30],"factorChanges":jumps[:30],
                  "invalidOHLCAcrossSeries":bad,
                  "adjustmentCrossCheck":"PASS" if passed else "REVIEW"})
            except Exception as exc:
                errors.append({"code":code,"error":str(exc)})
            if idx%5==0:
                print(f"cross-check progress {idx}/100; completed={len(results)} errors={len(errors)}",flush=True)
            time.sleep(0.02)
    finally:
        bs.logout()
    report={"version":"adjustment-crosscheck-v2","status":"AUDIT_ONLY",
      "provider":"BaoStock hfq and corporate-action factors; cached qfq/raw from independently audited datasets",
      "checked":len(results),"errors":errors,"results":results,
      "summary":{"pass":sum(x["adjustmentCrossCheck"]=="PASS" for x in results),
        "review":sum(x["adjustmentCrossCheck"]=="REVIEW" for x in results),
        "errors":len(errors)},
      "limitations":["This is a cross-check within BaoStock, not a second-vendor verification.",
        "Cached qfq/raw inputs are reused to avoid redundant API downloads.",
        "qfq/raw factor changes are flagged for corporate-action review, not automatically treated as errors.",
        "A stable qfq/hfq ratio checks internal consistency, not every corporate-action cash/share amount."]}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"summary":report["summary"],
      "reviewCodes":[x["code"] for x in results if x["adjustmentCrossCheck"]!="PASS"],
      "errors":errors},ensure_ascii=False),flush=True)

if __name__=="__main__":
    main()
