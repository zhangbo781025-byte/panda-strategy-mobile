#!/usr/bin/env python3
"""Independent raw-price cross-check against the stored forward-adjusted 100-stock series."""
import json, math, time, socket
from pathlib import Path
socket.setdefaulttimeout(20)
import baostock as bs
ROOT=Path(__file__).resolve().parents[1]
DATA=json.loads((ROOT/"independent-100-stock-data.json").read_text(encoding="utf-8"))
OUT=ROOT/"independent-100-stock-raw-audit.json"
FIELDS="date,code,open,high,low,close,preclose,volume,amount,turn,tradestatus,pctChg,isST"
def num(x):
    try:
        y=float(x)
        return y if math.isfinite(y) else None
    except (TypeError,ValueError): return None
def login():
    try: bs.logout()
    except Exception: pass
    r=bs.login()
    if r.error_code!="0": raise RuntimeError("Baostock login failed: "+r.error_msg)
def query(code,start,end):
    full=("sh." if code.startswith(("6","9")) else "sz.")+code
    last=None
    for attempt in range(3):
        try:
            q=bs.query_history_k_data_plus(full,FIELDS,start_date=start,end_date=end,frequency="d",adjustflag="3")
            if q.error_code!="0": raise RuntimeError(q.error_msg)
            out=[]
            while q.next():
                a=q.get_row_data()
                if len(a)!=len(FIELDS.split(",")): continue
                z=dict(zip(FIELDS.split(","),a))
                for k in ("open","high","low","close","preclose","pctChg"):
                    z[k]=num(z[k])
                z["isST"]=str(z["isST"]).strip()
                z["tradestatus"]=str(z["tradestatus"]).strip()
                out.append(z)
            if q.error_code!="0": raise RuntimeError(q.error_msg)
            return out
        except Exception as e:
            last=e
            if attempt<2:
                time.sleep(2**attempt); login()
    raise RuntimeError(f"{code} raw history failed: {last}")
def main():
    login()
    result={"version":"raw-price-crosscheck-v1","provider":"BaoStock adjustflag=3 (unadjusted)",
      "asOf":DATA["asOf"],"stocks":[],"summary":{}}
    try:
        for n,item in enumerate(DATA["items"],1):
            code=str(item["code"]).zfill(6)
            adjusted={x["date"]:x for x in item["history"]}
            # Backtest signals begin in late 2023; retain a warm-up buffer from 2022.
            # Fetching all 2018-onward bars for 100 stocks needlessly multiplies API latency.
            audit_start=max("2022-01-01",min(adjusted)); end=max(adjusted)
            adjusted={d:x for d,x in adjusted.items() if d>=audit_start}
            raw=query(code,audit_start,end)
            raw_by={x["date"]:x for x in raw}
            mismatches=[]; bad_ohlc=[]; bad_pct=[]; missing=[]; tradestatus0=[]
            for d,a in adjusted.items():
                r=raw_by.get(d)
                if not r:
                    missing.append(d); continue
                op,hi,lo,cl=[r.get(k) for k in ("open","high","low","close")]
                if None in (op,hi,lo,cl) or min(op,hi,lo,cl)<=0 or hi<max(op,cl,lo) or lo>min(op,cl,hi):
                    bad_ohlc.append(d)
                if r.get("tradestatus") not in ("1",""):
                    tradestatus0.append(d)
                pc=r.get("preclose"); pct=r.get("pctChg")
                if pc and pc>0 and pct is not None:
                    calc=(cl/pc-1)*100
                    if abs(calc-pct)>0.15:
                        bad_pct.append({"date":d,"calculatedPct":round(calc,4),"providerPct":round(pct,4),"diffPp":round(calc-pct,4)})
                ac=num(a.get("close"))
                if ac and cl:
                    ratio=ac/cl
                    mismatches.append((d,ratio))
            ratios=[x[1] for x in mismatches]
            ratio_jumps=[]
            for (d1,v1),(d2,v2) in zip(mismatches,mismatches[1:]):
                if v1 and abs(v2/v1-1)>0.005:
                    ratio_jumps.append({"from":d1,"to":d2,"ratioChangePct":round((v2/v1-1)*100,4)})
            result["stocks"].append({"code":code,"name":item.get("name"),"rawBars":len(raw),
              "adjustedBarsAudited":len(adjusted),"auditStart":audit_start,"missingRawDates":missing[:30],"missingRawCount":len(missing),
              "invalidRawOHLC":bad_ohlc[:30],"invalidRawOHLCCount":len(bad_ohlc),
              "pctChgFormulaMismatch":bad_pct[:30],"pctChgMismatchCount":len(bad_pct),
              "nonTradingStatusDates":tradestatus0[:30],"nonTradingStatusCount":len(tradestatus0),
              "adjustmentRatioMin":round(min(ratios),8) if ratios else None,
              "adjustmentRatioMax":round(max(ratios),8) if ratios else None,
              "adjustmentRatioJumpCount":len(ratio_jumps),"adjustmentRatioJumps":ratio_jumps[:30],
              "rawHistory":raw})
            print(f"RAW AUDIT {n}/100 {code}: raw={len(raw)} missing={len(missing)} pctMismatch={len(bad_pct)}",flush=True)
        result["summary"]={"stocks":len(result["stocks"]),
          "rawBars":sum(x["rawBars"] for x in result["stocks"]),
          "missingRawDates":sum(x["missingRawCount"] for x in result["stocks"]),
          "invalidRawOHLC":sum(x["invalidRawOHLCCount"] for x in result["stocks"]),
          "pctChgFormulaMismatches":sum(x["pctChgMismatchCount"] for x in result["stocks"]),
          "adjustmentRatioJumps":sum(x["adjustmentRatioJumpCount"] for x in result["stocks"])}
        result["status"]="RAW_FETCHED_REQUIRES_REVIEW"
        OUT.write_text(json.dumps(result,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
        print(json.dumps(result["summary"],ensure_ascii=False),flush=True)
    finally:
        bs.logout()
if __name__=="__main__": main()
