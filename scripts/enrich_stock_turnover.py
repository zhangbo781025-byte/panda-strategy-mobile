#!/usr/bin/env python3
"""Enrich stock-pool daily histories with observed turnover-rate data.

Primary: Baostock daily 'turn' field (percentage points); fallback: Eastmoney
daily K-line f61. Turnover ratio is unit-invariant, but raw values are never
derived from volume or amount.
"""
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"stock-pool-data.json"
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEAD={"User-Agent":UA,"Accept":"application/json,text/plain,*/*","Referer":"https://quote.eastmoney.com/"}

def fetch_baostock(code,start,end):
    import baostock as bs
    symbol=("sh." if str(code).startswith(("5","6","9")) else "sz.")+str(code)
    rs=bs.query_history_k_data_plus(symbol,"date,turn",start_date=start,end_date=end,
        frequency="d",adjustflag="2")
    if rs.error_code!="0":
        raise RuntimeError("Baostock "+rs.error_msg)
    out={}
    while rs.next():
        row=dict(zip(rs.fields,rs.get_row_data()))
        try:
            value=float(row.get("turn") or "")
            if value>0:
                out[row["date"]]=value
        except (TypeError,ValueError,KeyError):
            continue
    if len(out)<30:
        raise RuntimeError("Baostock valid turnover rows <30: "+str(len(out)))
    return out

def fetch_eastmoney(code):
    market="1" if str(code).startswith(("5","6","9")) else "0"
    params={"secid":f"{market}.{code}","fields1":"f1,f2,f3,f4,f5,f6",
        "fields2":"f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt":"101","fqt":"0","end":"20500101","lmt":"760",
        "ut":"7eea3edcaed734bea9cbfc24409ed989"}
    errors=[]
    for host in ("https://push2his.eastmoney.com","https://push2delay.eastmoney.com","https://push2.eastmoney.com"):
        try:
            url=host+"/api/qt/stock/kline/get?"+urllib.parse.urlencode(params)
            req=urllib.request.Request(url,headers=HEAD)
            with urllib.request.urlopen(req,timeout=15) as response:
                payload=json.loads(response.read().decode("utf-8","replace"))
            rows=(payload.get("data") or {}).get("klines") or []
            out={}
            for row in rows:
                a=row.split(",")
                if len(a)<11 or not a[0]: continue
                try: value=float(a[10])
                except (TypeError,ValueError): continue
                if value>0 and value<=100: out[str(a[0])[:10]]=value
            if len(out)>=30:return out
            errors.append(host+" turnover rows="+str(len(out)))
        except Exception as exc:
            errors.append(host+" "+str(exc))
        time.sleep(.2)
    raise RuntimeError("; ".join(errors))

def main():
    data=json.loads(DATA.read_text(encoding="utf-8"))
    items=data.get("items") or []
    try:
        import baostock as bs
        login=bs.login()
        if login.error_code!="0": raise RuntimeError("Baostock login failed: "+login.error_msg)
    except Exception as exc:
        raise RuntimeError("Baostock unavailable: "+str(exc))
    total=matched=updated=0
    source_counts={"Baostock":0,"Eastmoney":0}
    unavailable=[]
    try:
        for item in items:
            code=str(item.get("code"))
            bars=item.get("history") or []
            dates=[str(b.get("date"))[:10] for b in bars if b.get("date")]
            values={}; source=""; errors=[]
            if dates:
                try:
                    values=fetch_baostock(code,min(dates),max(dates))
                    source="Baostock"
                except Exception as exc:
                    errors.append("Baostock: "+str(exc))
                    try:
                        values=fetch_eastmoney(code)
                        source="Eastmoney"
                    except Exception as exc2:
                        errors.append("Eastmoney: "+str(exc2))
            for bar in bars:
                total+=1
                value=values.get(str(bar.get("date"))[:10])
                if value is not None:
                    matched+=1
                    if bar.get("turnover")!=value:
                        bar["turnover"]=value
                        updated+=1
            if source: source_counts[source]+=1
            coverage=sum(1 for b in bars if b.get("turnover") is not None and float(b.get("turnover") or 0)>0)/len(bars)*100 if bars else 0
            if coverage<80:
                unavailable.append({"code":code,"name":item.get("name"),
                    "turnoverCoveragePct":round(coverage,2),"source":source,
                    "providerRows":len(values),"error":"; ".join(errors)})
            print("[TURNOVER]",code,"source",source or "NONE","providerRows",len(values),
                "matched",sum(1 for b in bars if str(b.get("date"))[:10] in values),
                "coveragePct",round(coverage,2),flush=True)
            time.sleep(.03)
    finally:
        bs.logout()
    coverage=matched/total*100 if total else 0
    data["turnoverDataAudit"]={"source":"Baostock turn (primary), Eastmoney f61 (fallback)",
        "matchedBars":matched,"totalBars":total,"matchedCoveragePct":round(coverage,2),
        "updatedBars":updated,"sourceCounts":source_counts,
        "lowCoverageCount":len(unavailable),"lowCoverage":unavailable}
    DATA.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
    print("[TURNOVER AUDIT]",json.dumps(data["turnoverDataAudit"],ensure_ascii=False),flush=True)
    if coverage<95:
        raise RuntimeError("Turnover history coverage below 95%; refusing to treat the dataset as complete.")

if __name__=="__main__":
    main()
