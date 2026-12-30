#!/usr/bin/env python3
"""Refresh and backtest the user's 91-stock candidate universe using adjusted daily bars.
History is capped at provider availability (760 sessions); never fabricate pre-listing bars."""
import concurrent.futures, datetime as dt, json, math, time, urllib.parse, urllib.request, sys
from pathlib import Path

POOL=json.loads(Path("stock-pool.json").read_text(encoding="utf-8"))["items"]
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEAD={"User-Agent":UA,"Accept":"application/json,text/plain,*/*","Referer":"https://quote.eastmoney.com/"}

def get_json(url, referer=None):
    h=dict(HEAD)
    if referer: h["Referer"]=referer
    req=urllib.request.Request(url,headers=h)
    with urllib.request.urlopen(req,timeout=10) as r: return json.loads(r.read().decode("utf-8","replace"))

def eastmoney(code):
    market="1" if code.startswith(("5","6","9")) else "0"
    p={"secid":f"{market}.{code}","fields1":"f1,f2,f3,f4,f5,f6","fields2":"f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61","klt":"101","fqt":"1","end":"20500101","lmt":"760","ut":"7eea3edcaed734bea9cbfc24409ed989"}
    errors=[]
    for host in ("https://push2his.eastmoney.com","https://push2delay.eastmoney.com","https://push2.eastmoney.com"):
        try:
            j=get_json(host+"/api/qt/stock/kline/get?"+urllib.parse.urlencode(p))
            rows=(j.get("data") or {}).get("klines") or []
            bars=[]
            for row in rows:
                a=row.split(",")
                if len(a)<7: continue
                c=float(a[2] or 0)
                if c<=0: continue
                bars.append({"date":a[0],"open":float(a[1] or c),"close":c,"high":float(a[3] or c),"low":float(a[4] or c),"volume":float(a[5] or 0),"amount":float(a[6] or 0),"turnover":float(a[10]) if len(a)>10 and a[10] else None,"source":"东方财富日K","adjustment":"前复权"})
            if len(bars)>=60:return bars[-760:]
            errors.append(host+" bars="+str(len(bars)))
        except Exception as e: errors.append(host+" "+str(e))
    raise RuntimeError("东方财富失败: "+"; ".join(errors))

def tencent(code):
    market="sh" if code.startswith(("5","6","9")) else "sz"
    symbol=market+code
    p=",".join((symbol,"day","","","760","qfq"))
    url="https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?"+urllib.parse.urlencode({"param":p})
    j=get_json(url,"https://gu.qq.com/")
    node=((j.get("data") or {}).get(symbol) or {})
    rows=node.get("qfqday") or []
    if isinstance(rows,dict):
        for key in ("data","klines","list","rows","qfqday"):
            if isinstance(rows.get(key),list):
                rows=rows[key];break
        else:
            rows=[rows] if any(k in rows for k in ("date","day","close")) else list(rows.values())
    def num(value,default=0.0):
        if isinstance(value,dict):
            for key in ("value","price","close","amount","volume","v","data"):
                if key in value:
                    return num(value[key],default)
            for child in value.values():
                try:return num(child,default)
                except Exception:pass
            return default
        try:return float(value) if value not in (None,"") else default
        except Exception:return default
    bars=[]
    for a in rows:
        if isinstance(a,dict):
            day=a.get("date") or a.get("day") or a.get("time") or ""
            c=num(a.get("close"))
            o=num(a.get("open"),c);hi=num(a.get("high"),c);lo=num(a.get("low"),c)
            v=num(a.get("volume"));amt=num(a.get("amount"),v*c*100)
        else:
            if not isinstance(a,(list,tuple)) or len(a)<6:continue
            day=a[0];o=num(a[1]);c=num(a[2]);hi=num(a[3],c);lo=num(a[4],c);v=num(a[5]);amt=num(a[6],v*c*100) if len(a)>6 else v*c*100
        if c<=0:continue
        bars.append({"date":str(day)[:10],"open":o or c,"close":c,"high":hi or c,"low":lo or c,"volume":v,"amount":amt,"turnover":None,"source":"腾讯财经日K","adjustment":"前复权"})
    if len(bars)<60:raise RuntimeError("腾讯前复权有效日K不足60根: "+str(len(bars)))
    return bars[-760:]

def fetch(item):
    errors=[]
    for fn in (eastmoney,tencent):
        for attempt in range(2 if fn is eastmoney else 1):
            try:return item,fn(item["code"])
            except Exception as e:
                errors.append(fn.__name__+": "+str(e))
                if attempt==0:time.sleep(.4)
    raise RuntimeError("；".join(errors))

def avg(a):return sum(a)/len(a) if a else 0.0

def metrics(bars):
    c=[x["close"] for x in bars];n=len(c)
    if n<60:raise ValueError("有效日线不足60根")
    last,prev=c[-1],c[-2]
    ma=lambda i,k:avg(c[i-k+1:i+1])
    ma5,ma10,ma20,ma60=ma(n-1,5),ma(n-1,10),ma(n-1,20),ma(n-1,60)
    prev10=ma(n-2,10)
    r=lambda k:(last/c[-k-1]-1)*100 if n>k else None
    vols=[x["volume"] for x in bars]
    vavg=avg(vols[-21:-1])
    amount20=avg([x["amount"] for x in bars[-20:]])/1e8
    rets=[c[i]/c[i-1]-1 for i in range(max(1,n-20),n)]
    volat=math.sqrt(avg([x*x for x in rets]))*math.sqrt(250)*100 if rets else None
    trend=int(last>ma10)+int(last>ma20)+int(ma20>ma60)
    momentum=max(0,min(100,50+(r(5) or 0)*4+(r(20) or 0)*1.6+(r(60) or 0)*.55))
    liquidity=max(0,min(100,amount20/10*100))
    volq=max(0,min(100,100-(volat or 0)*2))
    score=round(max(0,min(100,momentum*.45+trend/3*30+liquidity*.15+volq*.10)))
    above2=prev>prev10 and last>ma10
    below2=prev<prev10 and last<ma10
    return {"asOf":bars[-1]["date"],"close":last,"changePct":(last/prev-1)*100,"ma5":ma5,"ma10":ma10,"prevMa10":prev10,"ma20":ma20,"ma60":ma60,"r3":r(3),"r5":r(5),"r7":r(7),"r20":r(20),"r60":r(60),"volumeRatio":(vols[-1]/vavg if vavg else None),"amount20":amount20,"volatility":volat,"trend":trend,"score":score,"buySignal":above2 and last>ma20 and score>=55,"sellSignal":below2,"historyBars":n}

def backtest(bars):
    n=len(bars);warm=60
    if n<warm+10:return {"available":False,"reason":"有效前复权日线不足70根","bars":n}
    c=[x["close"] for x in bars]; fee_buy=.00125;fee_sell=.00175 # commission .025% + slippage .1%; sell stamp tax .05%
    equity=peak=1.;mdd=0.;in_pos=False;entry=0.;high=0.;hold=0;closed=[];days_in=0
    for i in range(warm,n):
        price,prev=c[i],c[i-1]
        ma=avg(c[i-9:i+1]);pma=avg(c[i-10:i])
        ma20=avg(c[i-19:i+1])
        buy=(prev>pma and price>ma and price>ma20)
        sell=(prev<pma and price<ma)
        if in_pos:
            hold+=1;days_in+=1;high=max(high,price)
            equity*=price/prev
            stop=price<=entry*.90 or price<=high*.90
            if stop or (sell and hold>=5):
                equity*=1-fee_sell
                closed.append((price/entry)*(1-fee_buy)*(1-fee_sell)-1)
                in_pos=False;entry=0.;high=0.;hold=0
        elif buy:
            equity*=1-fee_buy;in_pos=True;entry=price;high=price;hold=0
        peak=max(peak,equity);mdd=max(mdd,(peak-equity)/peak)
    openret=(c[-1]/entry)*(1-fee_buy)*(1-fee_sell)-1 if in_pos and entry else None
    final=equity*(1-fee_sell) if in_pos else equity
    test=n-warm
    total=(final-1)*100
    annual=(max(.000001,final)**(250/test)-1)*100
    bh=(c[-1]/c[warm-1]-1)*100
    wins=sum(1 for x in closed if x>0)
    return {"available":True,"bars":n,"testBars":test,"warmupBars":warm,"totalReturn":total,"annualizedReturn":annual,"maxDrawdown":mdd*100,"trades":len(closed),"winRate":wins/len(closed)*100 if closed else None,"buyHoldReturn":bh,"excessReturn":total-bh,"exposurePct":days_in/test*100,"openPosition":in_pos,"openTradeReturnPct":openret*100 if openret is not None else None,"feeBuyPct":fee_buy*100,"feeSellPct":fee_sell*100,"method":"前复权日线；前60根预热；MA10连续两日站上且收盘高于MA20买入，连续两日跌破MA10卖出；持有至少5日，10%硬止损/移动止损优先；佣金万2.5、滑点0.1%，卖出印花税0.05%；收盘信号按收盘价模拟，未计涨跌停成交约束"}

def main():
    results=[];fails=[]
    try:
        previous_payload=json.loads(Path("stock-pool-data.json").read_text(encoding="utf-8"))
        previous_by_code={x["code"]:x for x in previous_payload.get("items",[])}
    except Exception:
        previous_by_code={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        fs={ex.submit(fetch,x):x for x in POOL}
        for f in concurrent.futures.as_completed(fs):
            item=fs[f]
            try:
                it,bars=f.result()
                m=metrics(bars)
                results.append({**it,**m,"backtest":backtest(bars),"dataSource":bars[-1]["source"],"adjustment":bars[-1]["adjustment"],"history":bars})
                print("[OK]",it["code"],len(bars),bars[-1]["date"],flush=True)
            except Exception as e:
                fails.append({**item,"error":str(e)})
                print("[FAIL]",item["code"],str(e),file=sys.stderr,flush=True)
    market_vane=[]
    try:
        _,market_vane=fetch({"code":"588110","name":"科创成长ETF"})
        print("[OK] 588110 market regime history",len(market_vane),flush=True)
    except Exception as e:
        print("[WARN] 588110 market history unavailable:",str(e),file=sys.stderr,flush=True)
    cached_count=0
    for failed in fails:
        old=previous_by_code.get(failed["code"])
        if old:
            cached=dict(old)
            cached["dataStatus"]="缓存历史（本次行情源失败）"
            cached["refreshError"]=failed.get("error")
            results.append(cached)
            cached_count+=1
    fresh_count=len(results)-cached_count
    results.sort(key=lambda x:x["score"],reverse=True)
    dates=[x["asOf"] for x in results]
    src={}
    for x in results:src[x["dataSource"]]=src.get(x["dataSource"],0)+1
    bt=[x for x in results if x["backtest"]["available"]]
    summary={}
    if bt:
        summary={"tested":len(bt),"avgTotalReturn":avg([x["backtest"]["totalReturn"] for x in bt]),"medianTotalReturn":sorted(x["backtest"]["totalReturn"] for x in bt)[len(bt)//2],"avgAnnualizedReturn":avg([x["backtest"]["annualizedReturn"] for x in bt]),"avgMaxDrawdown":avg([x["backtest"]["maxDrawdown"] for x in bt]),"avgBuyHoldReturn":avg([x["backtest"]["buyHoldReturn"] for x in bt]),"avgExcessReturn":avg([x["backtest"]["excessReturn"] for x in bt]),"avgWinRate":avg([x["backtest"]["winRate"] for x in bt if x["backtest"]["winRate"] is not None]),"totalTrades":sum(x["backtest"]["trades"] for x in bt)}
    payload={"ok":len(results)==len(POOL) and len(fails)==0,"version":"2026.12.28.47","asOf":min(dates) if dates else None,"generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"poolCount":len(POOL),"valid":len(results),"fresh":fresh_count,"cached":cached_count,"unavailable":fails,"sourceSummary":src,"backtestSummary":summary,"method":"用户指定91只个股候选池；每只最多760根前复权日线；按熊猫策略MA10双日确认+MA20过滤、5日最短持有、10%止损/移动止损做单股历史模拟；未复权/不足70根不纳入正式回测；回测为逐只独立模拟，不代表组合收益。","marketVane":market_vane,"items":results}
    Path("stock-pool-data.json").write_text(json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(json.dumps({"pool":len(POOL),"valid":len(results),"unavailable":len(fails),"asOf":payload["asOf"],"sources":src,"backtest":summary},ensure_ascii=False),flush=True)
    return 0 if len(results)==len(POOL) else 1

if __name__=="__main__":raise SystemExit(main())
