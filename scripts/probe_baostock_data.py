#!/usr/bin/env python3
"""Small live probe of Baostock historical universe and daily-bar APIs."""
import datetime as dt
import json
from pathlib import Path
import baostock as bs

OUT=Path("baostock-data-source-probe.json")

def rows_of(rs):
    rows=[]
    while rs.error_code=="0" and rs.next():
        rows.append(dict(zip(rs.fields,rs.get_row_data())))
    if rs.error_code!="0":
        raise RuntimeError(rs.error_msg)
    return rows

def main():
    login=bs.login()
    if login.error_code!="0":
        raise RuntimeError("Baostock login failed: "+login.error_msg)
    result={"version":"baostock-probe-1.0","checkedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"login":"success"}
    try:
        universe={}
        for day in ("2024-02-06","2026-12-28"):
            rs=bs.query_all_stock(day=day)
            items=rows_of(rs)
            stocks=[x for x in items if (x.get("code","").startswith(("sh.6","sz.0","sz.3","sh.688","bj.")))]
            universe[day]={"rows":len(items),"sample":items[:5],"stockLikeRows":len(stocks),"delistedOrInactiveRows":sum(x.get("tradeStatus")=="0" for x in items)}
        result["historicalUniverseSnapshots"]=universe
        fields="date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
        bars={}
        for code in ("sh.600000","sz.000001","sh.601318","sz.300750"):
            rs=bs.query_history_k_data_plus(code,fields,start_date="2024-01-01",end_date="2026-12-28",frequency="d",adjustflag="2")
            data=rows_of(rs)
            bars[code]={"rows":len(data),"first":data[0] if data else None,"last":data[-1] if data else None,
              "hasSTField":bool(data and "isST" in data[0]),"tradestatusValues":sorted(set(x.get("tradestatus","") for x in data))}
        result["dailyBarSamples"]=bars
        result["assessment"]={
          "historicalStockListApi":all(v["rows"]>1000 for v in universe.values()),
          "dailyHistoryApi":all(v["rows"]>400 for v in bars.values()),
          "hasHistoricalSTFlag":all(v["hasSTField"] for v in bars.values()),
          "note":"This is an API connectivity/coverage probe only. It does not yet prove complete survivorship-free coverage, corporate-action correctness, price-limit fills, or suitability for strategy promotion."
        }
    finally:
        bs.logout()
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__": main()
