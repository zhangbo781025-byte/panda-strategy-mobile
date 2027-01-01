#!/usr/bin/env python3
# Manual refresh trigger: 2026-12-31 fix short-IPO history certification
"""Refresh the active 88-stock universe and calculate the selected V20 live signals.
Fetches full IPO-to-current adjusted history; no daily backtest is run."""
import concurrent.futures, datetime as dt, json, math, time, urllib.parse, urllib.request, sys, threading, re, html, socket
from pathlib import Path

POOL=json.loads(Path("stock-pool.json").read_text(encoding="utf-8"))["items"]
BAOSTOCK_SEMAPHORE=threading.Semaphore(4)
BAOSTOCK_INIT_LOCK=threading.Lock()
BAOSTOCK_READY=False
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
HEAD={"User-Agent":UA,"Accept":"application/json,text/plain,*/*","Referer":"https://quote.eastmoney.com/"}
def ensure_baostock_login():
    global BAOSTOCK_READY
    import baostock as bs
    if BAOSTOCK_READY:
        return bs
    with BAOSTOCK_INIT_LOCK:
        if not BAOSTOCK_READY:
            login=bs.login()
            if login.error_code!="0":
                raise RuntimeError("Baostock备用数据源登录失败："+login.error_msg)
            BAOSTOCK_READY=True
    return bs


def get_json(url, referer=None):
    h=dict(HEAD)
    if referer: h["Referer"]=referer
    req=urllib.request.Request(url,headers=h)
    errors=[]
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req,timeout=8) as r:
                return json.loads(r.read().decode("utf-8","replace"))
        except Exception as exc:
            errors.append(str(exc))
            if attempt<1: time.sleep(0.5)
    raise RuntimeError("行情接口连续重试失败: "+" | ".join(errors))

def eastmoney(code, listing_date=None):
    """Fetch one consistently adjusted full-history series in a single provider request."""
    market="1" if code.startswith(("5","6","9")) else "0"
    start=dt.date.fromisoformat(listing_date) if listing_date else dt.date(1990,1,1)
    today=dt.date.today()
    errors=[]
    for host in ("https://push2his.eastmoney.com","https://push2delay.eastmoney.com","https://push2.eastmoney.com"):
        try:
            p={"secid":f"{market}.{code}","fields1":"f1,f2,f3,f4,f5,f6",
               "fields2":"f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
               "klt":"101","fqt":"1","beg":start.strftime("%Y%m%d"),
               "end":today.strftime("%Y%m%d"),"lmt":"10000",
               "ut":"7eea3edcaed734bea9cbfc24409ed989"}
            j=get_json(host+"/api/qt/stock/kline/get?"+urllib.parse.urlencode(p))
            rows=(j.get("data") or {}).get("klines") or []
            by_date={}
            for row in rows:
                x=row.split(",")
                if len(x)<11: raise RuntimeError("日K字段不足11列")
                close=float(x[2] or 0)
                if close<=0: continue
                by_date[x[0]]={"date":x[0],"open":float(x[1] or close),
                    "close":close,"high":float(x[3] or close),"low":float(x[4] or close),
                    "volume":float(x[5] or 0),"amount":float(x[6] or 0),
                    "turnover":float(x[10]) if x[10] else None,
                    "source":"东方财富单次全历史前复权日K","adjustment":"前复权"}
            bars=[by_date[k] for k in sorted(by_date)]
            if len(bars)<61: raise RuntimeError("单次全历史有效日K不足61根："+str(len(bars)))
            if bars[0]["date"]<listing_date or (dt.date.fromisoformat(bars[0]["date"])-start).days>45:
                raise RuntimeError("单次全历史首根日K与上市日期不匹配")
            return bars
        except Exception as exc:
            errors.append(host+": "+str(exc))
    raise RuntimeError("东方财富单次全历史前复权失败："+ " | ".join(errors))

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

def _baostock_history_worker(send_conn, code, listing_date):
    """Isolated Baostock process: hard parent deadline can kill a stuck SDK socket."""
    import baostock as bs
    try:
        login=bs.login()
        if login.error_code!="0":
            raise RuntimeError("Baostock登录失败："+login.error_msg)
        try:
            from baostock.common import context as bs_context
            sock=getattr(bs_context,"default_socket",None)
            if sock is not None:
                sock.settimeout(15)
        except Exception:
            pass
        market="sh" if code.startswith(("5","6","9")) else "sz"
        symbol=market+"."+code
        ipo=dt.date.fromisoformat(listing_date)
        today=dt.date.today()
        bars_by_date={}
        cursor=dt.date(ipo.year,1,1)
        while cursor<=today:
            end=min(dt.date(cursor.year+2,12,31),today)
            rs=bs.query_history_k_data_plus(
                symbol,
                "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg",
                start_date=cursor.isoformat(),end_date=end.isoformat(),
                frequency="d",adjustflag="2",
            )
            if rs.error_code!="0" and ("用户未登录" in str(rs.error_msg) or "未登录" in str(rs.error_msg)):
                # BaoStock occasionally drops its anonymous session between
                # multi-year chunks. Re-authenticate once and retry this exact
                # date range before marking the symbol unavailable.
                relogin=bs.login()
                if relogin.error_code=="0":
                    rs=bs.query_history_k_data_plus(
                        symbol,
                        "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg",
                        start_date=cursor.isoformat(),end_date=end.isoformat(),
                        frequency="d",adjustflag="2",
                    )
            if rs.error_code!="0":
                raise RuntimeError("Baostock区间查询失败 "+cursor.isoformat()+"~"+end.isoformat()+": "+rs.error_msg)
            chunk=[]
            while rs.next():
                x=dict(zip(rs.fields,rs.get_row_data()))
                day=x.get("date","")
                if not day or day<listing_date:
                    continue
                close=float(x.get("close") or 0)
                status=str(x.get("tradestatus") or "1")
                if close<=0 or status=="0":
                    continue
                volume=float(x.get("volume") or 0)
                amount=float(x.get("amount") or 0)
                if volume<=0 or amount<=0:
                    # Invalid/no-trade rows are excluded, never fabricated as tradable bars.
                    continue
                turn=float(x["turn"]) if x.get("turn") not in ("",None) else None
                chunk.append({
                    "date":day,"open":float(x.get("open") or close),"close":close,
                    "high":float(x.get("high") or close),"low":float(x.get("low") or close),
                    "preclose":float(x.get("preclose") or 0),"volume":volume,"amount":amount,
                    "turnover":turn,"pctChg":float(x["pctChg"]) if x.get("pctChg") not in ("",None) else None,
                    "tradeStatus":status,"source":"Baostock分段全历史日K","adjustment":"前复权",
                })
            for bar in chunk:
                bars_by_date[bar["date"]]=bar
            cursor=dt.date(end.year+1,1,1)
        bars=[bars_by_date[k] for k in sorted(bars_by_date)]
        if len(bars)<61:
            raise RuntimeError("上市以来有效前复权日线不足61根")
        if bars[0]["date"]<listing_date or (dt.date.fromisoformat(bars[0]["date"])-ipo).days>45:
            raise RuntimeError("分段历史首根日K与上市日期不匹配：IPO="+listing_date+" first="+bars[0]["date"])
        # Historical turnover may be absent in very old provider records.
        # Preserve the real bars and report coverage; current signal inputs are
        # gated separately on the latest 60 sessions in fetch().
        send_conn.send((True,bars))
    except BaseException as exc:
        try: send_conn.send((False,str(exc)))
        except Exception: pass
    finally:
        try: bs.logout()
        except Exception: pass
        try: send_conn.close()
        except Exception: pass


def _baostock_listing_worker(send_conn):
    import baostock as bs
    try:
        login=bs.login()
        if login.error_code!="0":
            raise RuntimeError("Baostock上市日期登录失败："+login.error_msg)
        try:
            from baostock.common import context as bs_context
            sock=getattr(bs_context,"default_socket",None)
            if sock is not None:
                sock.settimeout(15)
        except Exception:
            pass
        basic=bs.query_stock_basic()
        if basic.error_code!="0":
            raise RuntimeError("Baostock上市日期清单失败："+basic.error_msg)
        mapping={}
        while basic.next():
            row=dict(zip(basic.fields,basic.get_row_data()))
            code=str(row.get("code") or "").split(".")[-1]
            ipo=str(row.get("ipoDate") or "")
            if code and ipo:
                mapping[code]=ipo
        send_conn.send((True,mapping))
    except BaseException as exc:
        try: send_conn.send((False,str(exc)))
        except Exception: pass
    finally:
        try: bs.logout()
        except Exception: pass
        try: send_conn.close()
        except Exception: pass


def _run_isolated_process(target, args, timeout_seconds, label):
    import multiprocessing
    ctx=multiprocessing.get_context("spawn")
    recv_conn,send_conn=ctx.Pipe(duplex=False)
    proc=ctx.Process(target=target,args=(send_conn,*args))
    proc.start()
    send_conn.close()
    try:
        if not recv_conn.poll(timeout_seconds):
            if proc.is_alive():
                proc.terminate()
                proc.join(5)
                if proc.is_alive() and hasattr(proc,"kill"):
                    proc.kill()
                    proc.join(5)
            raise TimeoutError(label+"超过"+str(timeout_seconds)+"秒，已终止卡死的数据连接")
        ok,payload=recv_conn.recv()
        proc.join(5)
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
        if not ok:
            raise RuntimeError(label+"失败："+str(payload))
        return payload
    finally:
        recv_conn.close()
        if proc.is_alive():
            proc.terminate()
            proc.join(5)


def baostock(code, listing_date):
    # BaoStock uses a shared anonymous server session; serialize isolated
    # worker logins so concurrent processes cannot invalidate each other's session.
    with BAOSTOCK_SEMAPHORE:
        return _run_isolated_process(
            _baostock_history_worker,(code,listing_date),90,
            "Baostock "+code+" 全历史采集"
        )


def baostock_listing_dates():
    return _run_isolated_process(
        _baostock_listing_worker,(),90,"Baostock上市日期清单"
    )


def eastmoney_listing_date_multi(code):
    """Try Eastmoney's three quote hosts for IPO date; never wait indefinitely."""
    import urllib.request, urllib.error
    market="1" if code.startswith(("5","6","9")) else "0"
    params="secid="+market+"."+code+"&fields=f57,f58,f189&ut=7eea3edcaed734bea9cbfc24409ed989"
    errors=[]
    for host in ("https://push2.eastmoney.com","https://push2his.eastmoney.com","https://push2delay.eastmoney.com"):
        try:
            req=urllib.request.Request(host+"/api/qt/stock/get?"+params,headers={"User-Agent":"Mozilla/5.0","Referer":"https://quote.eastmoney.com/"})
            with urllib.request.urlopen(req,timeout=6) as response:
                data=json.loads(response.read().decode("utf-8")).get("data") or {}
            raw=str(data.get("f189") or "")
            if len(raw)==8 and raw.isdigit():
                return raw[:4]+"-"+raw[4:6]+"-"+raw[6:8]
            errors.append(host+":上市日期字段为空")
        except Exception as exc:
            errors.append(host+":"+str(exc))
    raise RuntimeError("东方财富三节点上市日期均失败："+ " | ".join(errors))


def sina_listing_date(code):
    """Independent IPO-date source: Sina listed-company profile."""
    url=f"https://vip.stock.finance.sina.com.cn/corp/go.php/vCI_CorpInfo/stockid/{code}.phtml"
    req=urllib.request.Request(url,headers={"User-Agent":UA,"Referer":"https://finance.sina.com.cn/"})
    with urllib.request.urlopen(req,timeout=12) as response:
        raw=response.read()
    page=html.unescape(raw.decode("gbk","replace"))
    match=re.search(r"上市日期.{0,500}?(20\d{2}|19\d{2})[-年/](\d{1,2})[-月/](\d{1,2})",page,re.S)
    if not match:
        raise RuntimeError("新浪公司资料页未找到上市日期字段")
    year,month,day=map(int,match.groups())
    return dt.date(year,month,day).isoformat()



def sina_akshare(code, listing_date):
    """Fetch one full-range Sina qfq series; avoid mixing annual adjustment bases."""
    import akshare as ak
    symbol=("sh" if code.startswith(("5","6","9")) else "sz")+code
    start=dt.date.fromisoformat(listing_date); today=dt.date.today()
    df=ak.stock_zh_a_hist_sina(symbol=symbol,start_date=start.strftime("%Y%m%d"),
                               end_date=today.strftime("%Y%m%d"),adjust="qfq")
    if df is None or df.empty: raise RuntimeError("新浪单次全历史返回空数据")
    aliases={"date":"date","日期":"date","open":"open","开盘":"open","high":"high","最高":"high",
             "low":"low","最低":"low","close":"close","收盘":"close","volume":"volume",
             "成交量":"volume","amount":"amount","成交额":"amount","turnover":"turnover","换手率":"turnover"}
    frame=df.rename(columns={k:v for k,v in aliases.items() if k in df.columns})
    required={"date","open","high","low","close","volume","amount","turnover"}
    if not required.issubset(frame.columns):
        raise RuntimeError("新浪AKShare字段不完整，缺少："+",".join(sorted(required-set(frame.columns))))
    bars=[]
    for row in frame.to_dict("records"):
        day=str(row["date"])[:10]; close=float(row["close"] or 0)
        volume=float(row["volume"] or 0); amount=float(row["amount"] or 0); turnover=row["turnover"]
        if close<=0 or volume<=0 or amount<=0 or turnover in (None,""): continue
        bars.append({"date":day,"open":float(row["open"] or close),"close":close,
            "high":float(row["high"] or close),"low":float(row["low"] or close),
            "volume":volume,"amount":amount,"turnover":float(turnover),
            "source":"新浪AKShare单次全历史前复权日K","adjustment":"前复权"})
    bars.sort(key=lambda x:x["date"])
    if len(bars)<61: raise RuntimeError("新浪AKShare单次全历史有效日K不足61根")
    if bars[0]["date"]<listing_date or (dt.date.fromisoformat(bars[0]["date"])-start).days>45:
        raise RuntimeError("新浪AKShare历史首根日K与上市日期不匹配")
    return bars

def tencent_akshare(code, listing_date):
    """Fetch one full-range Tencent qfq series; avoid mixing annual adjustment bases."""
    import akshare as ak
    market="sh" if code.startswith(("5","6","9")) else "sz"
    symbol=market+code
    start=dt.date.fromisoformat(listing_date); today=dt.date.today()
    df=ak.stock_zh_a_hist_tx(symbol=symbol,start_date=start.strftime("%Y%m%d"),
                            end_date=today.strftime("%Y%m%d"),adjust="qfq")
    if df is None or df.empty: raise RuntimeError("腾讯单次全历史返回空数据")
    aliases={"日期":"date","交易日期":"date","date":"date","开盘":"open","open":"open",
             "收盘":"close","close":"close","最高":"high","high":"high","最低":"low","low":"low",
             "成交量":"volume","volume":"volume","成交额":"amount","amount":"amount",
             "换手率":"turnover","turnover":"turnover"}
    frame=df.rename(columns={k:v for k,v in aliases.items() if k in df.columns})
    required={"date","open","close","high","low","volume","amount","turnover"}
    if not required.issubset(set(frame.columns)):
        raise RuntimeError("腾讯AKShare字段不完整，缺少："+",".join(sorted(required-set(frame.columns))))
    bars=[]
    for row in frame.to_dict("records"):
        day=str(row["date"])[:10]; close=float(row["close"] or 0)
        volume=float(row["volume"] or 0); amount=float(row["amount"] or 0); turnover=row["turnover"]
        if close<=0 or volume<=0 or amount<=0 or turnover in (None,""): continue
        bars.append({"date":day,"open":float(row["open"] or close),"close":close,
            "high":float(row["high"] or close),"low":float(row["low"] or close),
            "volume":volume,"amount":amount,"turnover":float(turnover),
            "source":"腾讯AKShare单次全历史前复权日K","adjustment":"前复权"})
    bars.sort(key=lambda x:x["date"])
    if len(bars)<61: raise RuntimeError("腾讯AKShare单次全历史有效日K不足61根")
    if bars[0]["date"]<listing_date or (dt.date.fromisoformat(bars[0]["date"])-start).days>45:
        raise RuntimeError("腾讯AKShare历史首根日K与上市日期不匹配")
    return bars

def _akshare_history_worker(send_conn, code, listing_date, provider):
    """Run AKShare in a killable child process; its HTTP stack can otherwise hang indefinitely."""
    try:
        socket.setdefaulttimeout(20)
        if provider == "sina":
            payload = sina_akshare(code, listing_date)
        elif provider == "tencent":
            payload = tencent_akshare(code, listing_date)
        else:
            raise RuntimeError("未知AKShare数据源："+str(provider))
        send_conn.send((True, payload))
    except BaseException as exc:
        try: send_conn.send((False, str(exc)))
        except Exception: pass
    finally:
        try: send_conn.close()
        except Exception: pass


def sina_akshare_isolated(code, listing_date):
    return _run_isolated_process(
        _akshare_history_worker, (code, listing_date, "sina"), 75,
        "新浪AKShare全历史抓取"
    )


def tencent_akshare_isolated(code, listing_date):
    return _run_isolated_process(
        _akshare_history_worker, (code, listing_date, "tencent"), 75,
        "腾讯AKShare全历史抓取"
    )


def validate_adjusted_price_series(bars, code, provider_name):
    """Reject malformed OHLC and implausible adjusted close discontinuities."""
    ordered=sorted(bars,key=lambda x:x["date"])
    max_jump=0.0; suspicious=[]
    for i,bar in enumerate(ordered):
        o,h,l,close=(float(bar.get(k) or 0) for k in ("open","high","low","close"))
        if min(o,h,l,close)<=0 or h+1e-8<max(o,close,l) or l-1e-8>min(o,close,h):
            raise RuntimeError(provider_name+" OHLC无效 "+str(code)+" "+str(bar.get("date")))
        if i==0: continue
        prev=float(ordered[i-1].get("close") or 0)
        if prev<=0: raise RuntimeError(provider_name+" 前收盘价无效 "+str(code))
        change=close/prev-1
        max_jump=max(max_jump,abs(change))
        # Large moves before China's daily price-limit regime (1996-12-16)
        # are not anomalous. Also do not call a multi-month suspension/data gap
        # a one-day price jump: adjacent provider records may not be adjacent sessions.
        previous_date=dt.date.fromisoformat(ordered[i-1]["date"])
        current_date=dt.date.fromisoformat(bar["date"])
        calendar_gap=(current_date-previous_date).days
        modern_limit_regime=current_date>=dt.date(1996,12,16)
        if i>=10 and modern_limit_regime and calendar_gap<=10 and abs(change)>0.35:
            suspicious.append({"previousDate":ordered[i-1]["date"],"date":bar["date"],
                "previousClose":prev,"close":close,"changePct":round(change*100,3)})
    if suspicious:
        raise RuntimeError(provider_name+"前复权序列存在>35%单日断层 "+str(code)+" count="+str(len(suspicious))+
            " examples="+json.dumps(suspicious[:5],ensure_ascii=False))
    return {"bars":len(ordered),"maxAbsDailyCloseChangePct":round(max_jump*100,3),
            "priceContinuity":"PASS","provider":provider_name}


def fetch(item, listing_date):
    # Prefer Eastmoney's full adjusted IPO-to-current history for fast refresh;
    # use Baostock only as fallback. Never merge partial series across providers.
    errors=[]
    bars=None
    for provider in (eastmoney, sina_akshare_isolated, tencent_akshare_isolated, baostock):
        try:
            candidate=provider(item["code"],listing_date)
            candidate=sorted(candidate,key=lambda x:x["date"])
            if len(candidate)<61:
                raise RuntimeError("有效前复权日线不足61根")
            dates=[x["date"] for x in candidate]
            if len(dates)!=len(set(dates)) or any(dates[i]>=dates[i+1] for i in range(len(dates)-1)):
                raise RuntimeError("日线日期重复或不递增")
            if any(x.get("adjustment")!="前复权" for x in candidate):
                raise RuntimeError("数据源返回非前复权日线")
            ipo=dt.date.fromisoformat(listing_date)
            first=dt.date.fromisoformat(dates[0])
            if first<ipo or (first-ipo).days>45:
                raise RuntimeError("历史首根日K与上市日期不匹配：IPO="+listing_date+" first="+dates[0])
            if any(x.get("volume",0)<=0 or x.get("amount",0)<=0 for x in candidate):
                raise RuntimeError("历史成交量/成交额存在空值或非正数")
            quality=validate_adjusted_price_series(candidate,item["code"],provider.__name__)
            recent_turnover=candidate[-min(60,len(candidate)):]
            if any(x.get("turnover") is None for x in recent_turnover):
                raise RuntimeError("最近60个有效交易日换手率存在缺失，不能认证当前信号")
            bars=candidate
            break
        except Exception as exc:
            errors.append(provider.__name__+": "+str(exc))
    if bars is None:
        raise RuntimeError("全部前复权历史数据源失败；"+"；".join(errors))
    return dict(item,listingDate=listing_date,priceQuality=quality),bars


def avg(a):return sum(a)/len(a) if a else 0.0

def metrics(bars, listing_date):
    c=[float(x["close"]) for x in bars];n=len(c)
    if n<61:raise ValueError("前复权有效日线不足61根，不能计算完整20/60日指标")
    ma=lambda i,k:avg(c[i-k+1:i+1])
    last,prev=c[-1],c[-2]
    ma10,prev10,ma10_two=ma(n-1,10),ma(n-2,10),ma(n-3,10)
    ma5,ma20,ma60=ma(n-1,5),ma(n-1,20),ma(n-1,60)
    gains=[max(c[i]-c[i-1],0) for i in range(1,15)]
    losses=[max(c[i-1]-c[i],0) for i in range(1,15)]
    ag,al=avg(gains),avg(losses)
    for i in range(15,n):
        change=c[i]-c[i-1]
        ag=(ag*13+max(change,0))/14
        al=(al*13+max(-change,0))/14
    rsi=100 if al==0 and ag>0 else (50 if al==0 else 100-100/(1+ag/al))
    vols=[float(x.get("volume") or 0) for x in bars]
    prior_volume=avg(vols[-21:-1])
    volume_ratio=vols[-1]/prior_volume if prior_volume>0 else None
    bar=bars[-1];high=float(bar.get("high") or last);low=float(bar.get("low") or last)
    clv=(last-low)/(high-low) if high>low else .5
    ma10_gap=(last/ma10-1)*100
    flags={"rsi":46<=rsi<=66,"volume":volume_ratio is not None and 1.15<=volume_ratio<=1.75,"clv":clv>=.60,"ma10Gap":0<=ma10_gap<=5}
    score=(.20 if flags["rsi"] else 0)+(.25 if flags["volume"] else 0)+(.45 if flags["clv"] else 0)+(.10 if flags["ma10Gap"] else 0)
    entry=c[-3]<=ma10_two and prev>prev10 and last>ma10
    exit_signal=prev<prev10 and last<ma10
    r=lambda k:(last/c[-k-1]-1)*100
    amounts=[float(x.get("amount") or 0) for x in bars[-20:]]
    daily_returns=[c[i]/c[i-1]-1 for i in range(n-20,n) if c[i-1]>0]
    volatility=math.sqrt(sum((x-avg(daily_returns))**2 for x in daily_returns)/len(daily_returns))*math.sqrt(250)*100 if len(daily_returns)==20 else None
    eligible=bars[-1].get("adjustment")=="前复权" and n>=260
    sample_status="V20长样本合格" if eligible else ("上市样本不足260根：保留全量行情，仅不参与V20长样本评分排名" if n<260 else "前复权认证未通过")
    turnover_valid=sum(1 for x in bars if x.get("turnover") is not None)
    recent_turnover=bars[-min(60,n):]
    recent_turnover_valid=sum(1 for x in recent_turnover if x.get("turnover") is not None)
    v20_pass=eligible and n>=260 and score>=.40
    return {
        "asOf":bars[-1]["date"],"historyStart":bars[0]["date"],"historyBars":n,"historyCoverage":"上市以来前复权全历史","listingDate":listing_date,"close":last,"changePct":(last/prev-1)*100,
        "prevClose":prev,"ma5":ma5,"ma10":ma10,"prevMa10":prev10,"ma20":ma20,"ma60":ma60,
        "r3":r(3),"r5":r(5),"r7":r(7),"r20":r(20),"r60":r(60),
        "rsi14":rsi,"volumeRatio":volume_ratio,"clv":clv,"ma10GapPct":ma10_gap,
        "v20Flags":flags,"v20Score":round(score,4),"v20Eligible":eligible,"v20Pass":v20_pass,"sampleStatus":sample_status,"v20SampleBarsRequired":260,
        "score":round(score*100,1),"buySignal":entry and v20_pass,"sellSignal":False,"trendExitCondition":exit_signal,
        "signalReason":"MA10上穿后三日确认且V20加权分≥0.40" if entry and v20_pass else ("MA10趋势退出条件满足（仅对已持仓标的执行）" if exit_signal else "等待V20筛选/MA10确认"),
        "stopLossPlan":"成本初始止损3.5% + 持仓最高收盘价移动止损6.5%",
        "amount20":avg(amounts)/1e8,"historyBars":n,
        "turnoverCoveragePct":round(turnover_valid/n*100,2),
        "turnoverMissingBars":n-turnover_valid,
        "turnoverRecentCoveragePct":round(recent_turnover_valid/len(recent_turnover)*100,2)
    }

def main():
    global BAOSTOCK_READY
    results=[];fails=[]
    try:
        previous_payload=json.loads(Path("stock-pool-data.json").read_text(encoding="utf-8"))
        previous_by_code={x["code"]:x for x in previous_payload.get("items",[])}
    except Exception:
        previous_by_code={}
    listing_dates={code:x.get("listingDate") for code,x in previous_by_code.items() if x.get("listingDate")}
    missing_dates=[x for x in POOL if x["code"] not in listing_dates]
    if missing_dates:
        # Fast path: query three Eastmoney hosts concurrently. Only use the
        # slow Baostock directory as a fallback for codes still unresolved.
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ipo_ex:
            futures={ipo_ex.submit(eastmoney_listing_date_multi,item["code"]):item["code"] for item in missing_dates}
            for future in concurrent.futures.as_completed(futures):
                code=futures[future]
                try:
                    listing_dates[code]=future.result()
                    print("[IPO-OK]",code,listing_dates[code],flush=True)
                except Exception as ipo_error:
                    print("[IPO-MISS]",code,str(ipo_error),file=sys.stderr,flush=True)
        missing_dates=[x for x in missing_dates if x["code"] not in listing_dates]
        # Independent IPO-date fallback via Sina company profile pages.
        if missing_dates:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as sina_ex:
                futures={sina_ex.submit(sina_listing_date,item["code"]):item["code"] for item in missing_dates}
                for future in concurrent.futures.as_completed(futures):
                    code=futures[future]
                    try:
                        listing_dates[code]=future.result()
                        print("[IPO-SINA-OK]",code,listing_dates[code],flush=True)
                    except Exception as ipo_error:
                        print("[IPO-SINA-MISS]",code,str(ipo_error),file=sys.stderr,flush=True)
        missing_dates=[x for x in missing_dates if x["code"] not in listing_dates]
        # Stable exchange-verified IPO dates are a deterministic fallback when all Eastmoney hosts
        # are temporarily unavailable and the Baostock stock-basic directory stalls.
        known_listing_dates={
            "688002":"2019-07-22","601528":"2021-06-25","002736":"2014-12-29",
            "600795":"1997-03-18","601857":"2007-11-05","000993":"2000-07-31",
            "601668":"2009-07-29","300164":"2011-01-13","601825":"2021-08-19",
            "600886":"1996-01-18","600025":"2017-12-15","600941":"2022-01-05",
        }
        for item in missing_dates:
            if item["code"] in known_listing_dates:
                listing_dates[item["code"]]=known_listing_dates[item["code"]]
                print("[IPO-STATIC-VERIFIED]",item["code"],listing_dates[item["code"]],flush=True)
        missing_dates=[x for x in missing_dates if x["code"] not in listing_dates]
        if missing_dates:
            try:
                fallback_dates=baostock_listing_dates()
                listing_dates.update(fallback_dates)
                print("[IPO] Baostock备用清单成功：",len(fallback_dates),flush=True)
            except Exception as exc:
                print("[WARN] Baostock上市日期备用清单超时：",str(exc),file=sys.stderr,flush=True)
            missing_dates=[x for x in missing_dates if x["code"] not in listing_dates]
            if missing_dates:
                raise RuntimeError("仍有证券无法核实上市日期："+",".join(x["code"] for x in missing_dates))
    unresolved=[x["code"] for x in POOL if not listing_dates.get(x["code"])]
    if unresolved: raise RuntimeError("以下证券缺少可验证上市日期："+",".join(unresolved))
    try:
        def fetch_one(item):
            return fetch(item,listing_dates[item["code"]])
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            fs={ex.submit(fetch_one,x):x for x in POOL}
            for f in concurrent.futures.as_completed(fs):
                item=fs[f]
                try:
                    it,bars=f.result()
                    m=metrics(bars,it.get("listingDate"))
                    results.append({**it,**m,"dataSource":bars[-1]["source"],"adjustment":bars[-1]["adjustment"],"history":bars})
                    print("[OK]",it["code"],len(bars),bars[-1]["date"],"IPO",it["listingDate"],flush=True)
                except Exception as e:
                    fails.append({**item,"error":str(e)})
                    print("[FAIL]",item["code"],str(e),file=sys.stderr,flush=True)
    finally:
        pass
    cached_count=0
    for failed in fails:
        old=previous_by_code.get(failed["code"])
        if old:
            cached=dict(old)
            cached.pop("backtest",None)
            cached["buySignal"]=False
            cached["sellSignal"]=False
            cached["v20Pass"]=False
            cached["v20Eligible"]=False
            cached["dataStatus"]="缓存历史（本次行情源失败）"
            cached["refreshError"]=failed.get("error")
            results.append(cached)
            cached_count+=1
    fresh_count=len(results)-cached_count
    results.sort(key=lambda x:(bool(x.get("v20Pass")),float(x.get("v20Score") or 0)),reverse=True)
    dates=[x["asOf"] for x in results]
    src={}
    for x in results:src[x["dataSource"]]=src.get(x["dataSource"],0)+1
    payload={"ok":len(results)==len(POOL) and len(fails)==0,"version":"2026.12.31.37","activeStrategyVersion":"2026.12.31.6","asOf":min(dates) if dates else None,"generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"poolCount":len(POOL),"valid":len(results),"fresh":fresh_count,"cached":cached_count,"unavailable":fails,"sourceSummary":src,"v20Eligible":sum(1 for x in results if x.get("v20Eligible")),"v20Pass":sum(1 for x in results if x.get("v20Pass")),"limitedHistory":sum(1 for x in results if len(x.get("history",[]))<260),"historyCertified":sum(1 for x in results if x.get("historyCoverage")=="上市以来前复权全历史" and len(x.get("history",[]))==x.get("historyBars")),"buySignals":sum(1 for x in results if x.get("buySignal")),"sellSignals":sum(1 for x in results if x.get("sellSignal")),"method":"个股V20：MA10上穿后三日确认；RSI14 46–66、量比1.15–1.75、CLV≥0.60、MA10偏离0–5%，权重20/25/45/10，评分≥0.40；成本初始止损3.5%+持仓最高收盘价移动止损6.5%；止损收盘确认、次日开盘执行。本任务只刷新行情和信号，不运行历史回测。","items":results}
    Path("stock-pool-data.json").write_text(json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
    print(json.dumps({"pool":len(POOL),"valid":len(results),"unavailable":len(fails),"asOf":payload["asOf"],"sources":src,"v20Eligible":payload["v20Eligible"],"v20Pass":payload["v20Pass"],"buySignals":payload["buySignals"],"sellSignals":payload["sellSignals"]},ensure_ascii=False),flush=True)
    return 0 if len(results)==len(POOL) and len(fails)==0 and all(x.get("historyCoverage")=="上市以来前复权全历史" and x.get("listingDate") and x.get("historyStart","") >= x.get("listingDate","") and len(x.get("history",[]))==x.get("historyBars",0) for x in results) else 1

if __name__=="__main__":raise SystemExit(main())
