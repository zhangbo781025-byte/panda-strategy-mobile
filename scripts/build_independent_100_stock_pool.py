#!/usr/bin/env python3
"""Build a reproducible, independent 100-stock universe and certify full histories."""
import json, random, re, sys, time
from datetime import date
from pathlib import Path
import akshare as ak
import baostock as bs

ROOT=Path(__file__).resolve().parents[1]
SEED=20270101
OLD=json.loads((ROOT/"stock-pool.json").read_text(encoding="utf-8"))
OLD_CODES={str(x["code"]).zfill(6) for x in OLD["items"]}
OFFENSIVE=("半导体","元器件","光学光电子","通信设备","软件开发","计算机设备","消费电子","电子化学品","互联网服务","IT服务","游戏","通信服务","自动化设备","专用设备","通用设备","航空装备","电子","光模块","电池")
DEFENSIVE=("银行","保险","电力","公用事业","煤炭","石油","天然气","港口","航运","铁路","高速公路","交通运输","水务","环保","燃气","能源金属")
def norm(v): return str(v).strip()
def main():
    lg=bs.login()
    if lg.error_code!="0": raise RuntimeError("Baostock login failed: "+lg.error_msg)
    records=[]
    try:
        basic=bs.query_stock_basic()
        while basic.error_code=="0" and basic.next():
            code,name,ipo,out_date,stock_type,status=basic.get_row_data()
            code=norm(code); name=norm(name)
            if not code or code[-6:] in OLD_CODES or stock_type!="1" or status!="1": continue
            short=code[-6:]
            if not re.fullmatch(r"\\d{6}",short) or short.startswith(("4","8")): continue
            if "ST" in name.upper() or "退" in name or "*" in name: continue
            if not ipo or ipo>"2022-01-01": continue
            ind=bs.query_stock_industry(code)
            if ind.error_code!="0" or not ind.next(): continue
            vals=ind.get_row_data()
            industry=norm(vals[2] if len(vals)>2 else "")
            if any(k in industry for k in OFFENSIVE): sleeve="TECH"
            elif any(k in industry for k in DEFENSIVE): sleeve="DEF"
            else: continue
            records.append({"code":short,"name":name,"industry":industry,"sleeve":sleeve,"ipoDate":ipo})
        if basic.error_code!="0": raise RuntimeError("Baostock stock-basic failed: "+basic.error_msg)
    except Exception:
        bs.logout()
        raise
    rng=random.Random(SEED)
    selected=[]
    for sleeve in ("TECH","DEF"):
        pool=[x for x in records if x["sleeve"]==sleeve]
        # Randomized order with deterministic seed; avoid concentration in one industry by round-robin sampling.
        groups={}
        for x in pool: groups.setdefault(x["industry"],[]).append(x)
        for g in groups.values(): rng.shuffle(g)
        industries=sorted(groups); rng.shuffle(industries)
        while len(selected)<(50 if sleeve=="TECH" else 100):
            progressed=False
            for ind in industries:
                if groups[ind]:
                    selected.append(groups[ind].pop()); progressed=True
                    if sum(x["sleeve"]==sleeve for x in selected)==50: break
            if not progressed: break
        if sum(x["sleeve"]==sleeve for x in selected)!=(50 if sleeve=="TECH" else 100):
            raise RuntimeError(f"{sleeve} eligible supply insufficient: {sum(x['sleeve']==sleeve for x in selected)} / 50")
    codes=[x["code"] for x in selected]
    if len(codes)!=100 or len(set(codes))!=100 or set(codes)&OLD_CODES: raise RuntimeError("pool uniqueness / old-pool exclusion failed")
    try:
        data=[]; rejected=[]
        end=date.today().isoformat()
        for n,x in enumerate(selected,1):
            rs=bs.query_history_k_data_plus("sh."+x["code"] if x["code"].startswith(("6","9")) else "sz."+x["code"],
              "date,code,open,high,low,close,volume,amount,turn,pctChg",
              start_date="2018-01-01",end_date=end,frequency="d",adjustflag="2")
            rows=[]
            while rs.error_code=="0" and rs.next():
                a=rs.get_row_data()
                if len(a)<10 or not a[0]: continue
                try:
                    row={"date":a[0],"code":x["code"],"open":float(a[2]),"high":float(a[3]),"low":float(a[4]),"close":float(a[5]),"volume":float(a[6] or 0),"amount":float(a[7] or 0),"turnover":float(a[8] or 0),"pctChg":float(a[9] or 0)}
                    if min(row[k] for k in ("open","high","low","close"))<=0: continue
                    if row["high"]<max(row["open"],row["close"],row["low"]) or row["low"]>min(row["open"],row["close"],row["high"]): continue
                    rows.append(row)
                except (ValueError,TypeError): continue
            rows.sort(key=lambda z:z["date"])
            if len(rows)<260 or not rows or (date.today()-date.fromisoformat(rows[-1]["date"])).days>10:
                rejected.append({"code":x["code"],"name":x["name"],"bars":len(rows),"lastDate":rows[-1]["date"] if rows else None,"reason":"insufficient_or_stale_history"})
            else:
                data.append(dict(x,adjustment="前复权",history=rows))
            if n%10==0: print(f"history {n}/100",flush=True)
        if rejected: raise RuntimeError("History certification failed: "+json.dumps(rejected,ensure_ascii=False))
        asof=min(x["history"][-1]["date"] for x in data)
        for x in data:
            x["history"]=[b for b in x["history"] if b["date"]<=asof]
        poolout={"version":"independent-100-v1","seed":SEED,"asOf":asof,"count":100,"oldPoolCount":len(OLD_CODES),"oldPoolOverlap":0,"selectionMethod":"Deterministic randomized, industry round-robin, 50 TECH + 50 DEF","items":[{k:x[k] for k in ("code","name","industry","sleeve")} for x in selected]}
        dataout={"version":"independent-100-data-v1","ok":True,"asOf":asof,"poolCount":100,"valid":len(data),"fresh":len(data),"cached":0,"unavailable":[],"items":data}
        (ROOT/"independent-100-stock-pool.json").write_text(json.dumps(poolout,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
        (ROOT/"independent-100-stock-data.json").write_text(json.dumps(dataout,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
        print(json.dumps({"pool":poolout,"dataAudit":{"ok":True,"valid":len(data),"asOf":asof}},ensure_ascii=False))
    finally: bs.logout()
if __name__=="__main__": main()
