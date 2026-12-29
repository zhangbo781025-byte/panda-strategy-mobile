#!/usr/bin/env python3
"""Enrich stock-pool daily histories with Eastmoney turnover-rate field f61."""
import concurrent.futures
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"stock-pool-data.json"
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEAD={"User-Agent":UA,"Accept":"application/json,text/plain,*/*","Referer":"https://quote.eastmoney.com/"}

def fetch_turnover(code):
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
            result={}
            for row in rows:
                a=row.split(",")
                if len(a)<11 or not a[0]: continue
                try: value=float(a[10])
                except Exception: continue
                if 0<=value<=100:
                    result[str(a[0])[:10]]=value
            if len(result)>=60:
                return str(code),result,None
            errors.append(host+" turnover bars="+str(len(result)))
        except Exception as exc:
            errors.append(host+" "+str(exc))
        time.sleep(.25)
    return str(code),{}, "; ".join(errors)

def main():
    data=json.loads(DATA.read_text(encoding="utf-8"))
    items=data.get("items") or []
    results={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures=[pool.submit(fetch_turnover,item.get("code")) for item in items]
        for f in concurrent.futures.as_completed(futures):
            code,values,error=f.result()
            results[code]=(values,error)
            print("[TURNOVER]",code,"bars",len(values),"error",error or "",flush=True)
    total=matched=updated=0
    unavailable=[]
    for item in items:
        code=str(item.get("code"))
        values,error=results.get(code,({}, "not fetched"))
        item_bars=item.get("history") or []
        for bar in item_bars:
            total+=1
            value=values.get(str(bar.get("date"))[:10])
            if value is not None:
                matched+=1
                if bar.get("turnover")!=value:
                    bar["turnover"]=value
                    updated+=1
        coverage=sum(1 for b in item_bars if b.get("turnover") is not None)/len(item_bars)*100 if item_bars else 0
        if coverage<80:
            unavailable.append({"code":code,"name":item.get("name"),"turnoverCoveragePct":round(coverage,2),
                "eastmoneyBars":len(values),"error":error})
    data["turnoverDataAudit"]={"source":"东方财富日K字段f61","matchedBars":matched,
        "totalBars":total,"matchedCoveragePct":round(matched/total*100,2) if total else 0,
        "updatedBars":updated,"lowCoverageCount":len(unavailable),"lowCoverage":unavailable}
    DATA.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print("[TURNOVER AUDIT]",json.dumps(data["turnoverDataAudit"],ensure_ascii=False),flush=True)

if __name__=="__main__":
    main()
