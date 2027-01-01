#!/usr/bin/env python3
"""Cross-sectional, point-in-time sector rotation and stock selection validation."""
import datetime as dt, json, math, statistics
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine
import stock_stop_grid_walkforward as grid
ROOT=Path(__file__).resolve().parents[1]
STOCK=ROOT/"stock-pool-data.json"; POOL=ROOT/"stock-pool.json"; ETF=ROOT/"recommendations.json"
OUT=ROOT/"stock-sector-rotation-multiround.json"
V20="V20_R01_T01_W01_S0.40"
COSTS=(1.0,)
# Sector sleeves; ambiguous stocks are excluded in directional regimes and retained in neutral regimes.
TECH={"002049","300476","603019","601138","300408","002384","300394","300502","301308","688036","688017","688005","688002","688001","300604","688981","688256","688041","688012","688008","002371","603501","603296","002938","000100","000725","300433","300115","002475","002241","601869","600522","600498"}
DEF={"600930","601868","001376","601398","601288","000723","601336","601319","601628","601601","601658","601528","601988","600015","601318","600036","601088","601939","600348","601187","000552","601699","601229","600039","600900","600740","601225","600674","601991","003816","601985","600905","600985","000983","601898","600938","600795","600011","601857","000993","300164","601825","600886","600025","600050","601728","600941"}
THRESHOLDS=(0.10,0.15,0.20,0.25,0.30,0.35,0.40,0.45,0.50,0.55,0.60,0.65,0.70)
def date(x): return engine.normalize_market_date(x)
def make_regimes(etf, period=10):
    v=next((x for x in etf["items"] if str(x.get("code"))=="588110"),None)
    if not v or v.get("adjustment")!="前复权" or v.get("historyCoverage")!="Baostock ETF全历史": raise RuntimeError("588110全历史认证失败")
    bars=sorted(v["history"],key=lambda x:date(x["date"]))
    if len(bars)<260: raise RuntimeError("588110历史不足")
    c=[float(x["close"]) for x in bars]; raw=[]
    for i in range(len(c)):
        if i<period: raw.append("UNKNOWN"); continue
        ma_today=sum(c[i-period+1:i+1])/period
        ma_prev=sum(c[i-period:i])/period
        if c[i]>ma_today and c[i-1]>ma_prev: state="BULL"
        elif c[i]<ma_today and c[i-1]<ma_prev: state="BEAR"
        else: state="SIDEWAYS"
        raw.append(state)
    labels={}
    for i,b in enumerate(bars):
        if raw[i]!="UNKNOWN": labels[date(b["date"])]=raw[i]
    return labels,{"bars":len(bars),"start":bars[0]["date"],"end":bars[-1]["date"],"days":{s:sum(v==s for v in labels.values()) for s in ("BULL","BEAR","SIDEWAYS")}}
def med(xs):
    xs=[x for x in xs if x is not None]
    return round(statistics.median(xs),3) if xs else None
def agg(rows,field):
    # Buckets already contain the selected fold metrics (full / inSample / outOfSample).
    # Do not index the fold a second time; that silently discarded every valid result.
    xs=[x for x in rows if x and x.get("totalReturnPct") is not None]
    if not xs:return {"stocks":0,"trades":0}
    keys=("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct")
    out={"stocks":len(xs),"trades":sum(x.get("trades",0) for x in xs)}
    for k in keys: out["median_"+k]=med([x.get(k) for x in xs])
    return out
def rank_exit_cutoff(variant):
    """Return the same cross-sectional percentile used by entry for rank-based exits."""
    if "_EXIT_RANK" not in variant and "_EXIT_REGIME_RANK" not in variant:
        return None
    if "_RS" not in variant:
        raise ValueError(f"Rank exit requires an explicit _RS percentile: {variant}")
    raw=variant.split("_RS",1)[1].split("_",1)[0]
    try:
        cutoff=int(raw)/100
    except ValueError as exc:
        raise ValueError(f"Invalid rank-exit percentile in variant: {variant}") from exc
    if not 0 < cutoff <= 1:
        raise ValueError(f"Rank-exit percentile out of range: {cutoff}")
    return cutoff

def execution_limit_context(code, day, raw_bar, adjusted_open, adjusted_prev):
    """Return exchange-tick-rounded limit thresholds from unadjusted raw prices."""
    def tick_price(value):
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    raw_bar = raw_bar or {}
    raw_prev = raw_bar.get("preclose")
    raw_open = raw_bar.get("open")
    if raw_prev is not None and raw_open is not None:
        try:
            prev=float(raw_prev); op=float(raw_open)
            if prev>0 and op>0:
                if str(code).startswith("688"):
                    pct=0.20
                elif str(code).startswith("300"):
                    if str(day)>="2020-08-24": pct=0.20
                    elif str(raw_bar.get("isST","")).strip() in ("1","true","True"): pct=0.05
                    else: pct=0.10
                elif str(raw_bar.get("isST","")).strip() in ("1","true","True"):
                    pct=0.05
                else:
                    pct=0.10
                return op, tick_price(prev*(1+pct)), tick_price(prev*(1-pct)), True
        except (TypeError,ValueError):
            pass
    # Conservative fallback: never use intraday high/low to infer an opening fill.
    try:
        op=float(adjusted_open); prev=float(adjusted_prev)
        if op>0 and prev>0:
            pct=0.20 if str(code).startswith(("300","688")) else 0.10
            return op, tick_price(prev*(1+pct)), tick_price(prev*(1-pct)), False
    except (TypeError,ValueError):
        pass
    return None,None,None,False


def run_portfolio(prepared, labels_by_period, ranks_by_weight, consensus_ranks_by_band, filt, variant, dates):
    band = int(variant.split("_B",1)[1].split("_",1)[0]) if "CONSENSUS_B" in variant else None
    period = band if band is not None else 1 if "CONSENSUS" in variant else 0 if "BREADTH" in variant else 20 if "MA20" in variant else 50 if "MA50" in variant else 10
    labels = labels_by_period[period]
    rank_weight = 0.30 if "_W30" in variant else 0.60 if "_W60" in variant else 0.75 if "_W75" in variant else 0.45
    ranks = consensus_ranks_by_band[band if band is not None else 60][rank_weight] if ("CONSENSUS" in variant and "_RS" in variant) else ranks_by_weight[rank_weight]
    exit_regime="_EXIT_REGIME" in variant
# Combined policy names place EXIT_REGIME before RANK; recognize both suffix layouts.
    exit_rank=("_EXIT_RANK" in variant) or ("_EXIT_REGIME_RANK" in variant)
    exit_rank_confirm=2 if "RANK2" in variant else 1
    rank_cutoff=rank_exit_cutoff(variant)
    cash=1.0; positions={}; pending_exit=set(); equity=[]; trade_returns=[]
    buy_fees=0.0; sell_fees=0.0
    raw_limit_checks=0; fallback_limit_checks=0
    blocked_limit_up_buys=0; blocked_limit_down_sells=0
    market_prev={date(dates[i]):date(dates[i-1]) for i in range(1,len(dates))}
    for day in dates:
        sold_today=set()
        # Confirmed MA10 exits execute at the next session open.
        for code in list(positions):
            p=prepared[code]
            exit_signal=(day in p["sell"] or code in pending_exit)
            signal_day=market_prev.get(date(day))
            state=labels.get(signal_day,"UNKNOWN") if signal_day else "UNKNOWN"
            sector=p["sector"]
            if exit_regime and ((state=="BULL" and sector!="TECH") or (state=="BEAR" and sector!="DEF") or (state=="SIDEWAYS" and "NEUTRAL_CASH" in variant)):
                exit_signal=True
            if exit_rank:
                # ranks are keyed by execution day, but contain only features from
                # the preceding signal-day close (rank_days follows this contract).
                held_rank=ranks.get((code,date(day)))
                if held_rank:
                    if held_rank.get("rankPct",1)>rank_cutoff:
                        p["rankExitStreak"]=p.get("rankExitStreak",0)+1
                    else:
                        p["rankExitStreak"]=0
                    if p["rankExitStreak"]>=exit_rank_confirm: exit_signal=True
                else:
                    p["rankExitStreak"]=0
            if not exit_signal: continue
            f=p["bydate"].get(day); row=f["row"] if f else None
            if not row: pending_exit.add(code); continue
            op=float(row["bar"].get("open") or 0)
            prev=p["prevClose"].get(day)
            if op<=0 or not prev: pending_exit.add(code); continue
            raw_bar=p.get("rawByDate",{}).get(date(day))
            if p.get("requireRaw") and not raw_bar:
                raise RuntimeError(f"{code} {day}: missing independent raw bar for execution")
            limit_open,upper,lower,used_raw=execution_limit_context(code,day,raw_bar,op,prev)
            if p.get("requireRaw") and not used_raw:
                raise RuntimeError(f"{code} {day}: raw open/preclose unavailable; refusing adjusted-price fallback")
            if used_raw: raw_limit_checks+=1
            else: fallback_limit_checks+=1
            # Do not use the day's later high/low to infer whether an opening order filled.
            locked_down=(limit_open is not None and limit_open<=lower+0.001)
            if locked_down:
                blocked_limit_down_sells+=1
                pending_exit.add(code); continue
            pos=positions.pop(code); notional=pos["shares"]*op
            fee=notional*base.SELL_COST; sell_fees+=fee
            proceeds=notional-fee
            trade_returns.append((proceeds/pos["capital"]-1)*100)
            cash+=proceeds; pending_exit.discard(code); sold_today.add(code)
        candidates=[]
        for code,p in prepared.items():
            cands=p["buy"].get(day)
            if not cands: continue
            signal=cands[0]; signal_day=date(signal["date"])
            if not filt(signal): continue
            state=labels.get(signal_day,"UNKNOWN"); sector=p["sector"]
            neutral = state=="SIDEWAYS"
            if variant=="V20_ALL": allowed=True
            elif neutral and "NEUTRAL_CASH" in variant: allowed=False
            elif neutral and "NEUTRAL_TECHDEF" in variant: allowed=sector in ("TECH","DEF")
            elif neutral and "NEUTRAL_TECH" in variant: allowed=sector=="TECH"
            elif neutral and "NEUTRAL_DEF" in variant: allowed=sector=="DEF"
            else: allowed=(neutral or state=="BULL" and sector=="TECH" or state=="BEAR" and sector=="DEF")
            rk=ranks.get((code,date(day)))
            if not allowed: continue
            base_variant=variant.split("_W")[0]
            threshold_map={"ROTATION_MA10_RS10":0.10,"ROTATION_MA10_RS15":0.15,"ROTATION_MA10_RS20":0.20,"ROTATION_MA10_RS25":0.25,"ROTATION_MA10_RS30":0.30,"ROTATION_MA10_RS35":0.35,"ROTATION_MA10_RS40":0.40,"ROTATION_MA10_RS45":0.45,"ROTATION_MA10_RS50":0.50,"ROTATION_MA10_RS55":0.55,"ROTATION_MA10_RS60":0.60,"ROTATION_MA10_RS65":0.65,"ROTATION_MA10_RS70":0.70}
            if "_RS" in variant:
                threshold=int(variant.rsplit("RS",1)[1].split("_")[0])/100
                ranked=True
            elif base_variant in threshold_map:
                threshold=threshold_map[base_variant]
                ranked=True
            else:
                ranked=False
            if ranked:
                if not rk or rk["rankPct"]>threshold: continue
                candidates.append((rk["rankPct"],-(rk["score"] or -999),code,signal))
            else:
                strength=(signal["close"]/signal["ma10"]-1) if signal.get("ma10") else -999
                candidates.append((-strength,0,code,signal))
        candidates.sort()
        for _,__,code,signal in candidates:
            if len(positions)>=4 or cash<=1e-9: break
            if code in positions or code in sold_today: continue
            p=prepared[code]; f=p["bydate"].get(day); row=f["row"] if f else None
            if not row: continue
            op=float(row["bar"].get("open") or 0); prev=float(signal["close"])
            if op<=0 or prev<=0: continue
            raw_bar=p.get("rawByDate",{}).get(date(day))
            if p.get("requireRaw") and not raw_bar:
                raise RuntimeError(f"{code} {day}: missing independent raw bar for execution")
            limit_open,upper,lower,used_raw=execution_limit_context(code,day,raw_bar,op,prev)
            if p.get("requireRaw") and not used_raw:
                raise RuntimeError(f"{code} {day}: raw open/preclose unavailable; refusing adjusted-price fallback")
            if used_raw: raw_limit_checks+=1
            else: fallback_limit_checks+=1
            # An opening print at the upper limit is not assumed executable;
            # intraday unlocking cannot be back-projected into an open fill.
            locked_up=(limit_open is not None and limit_open>=upper-0.001)
            if locked_up:
                blocked_limit_up_buys+=1
                continue
            equity_open=cash+sum(x["shares"]*x["last_close"] for x in positions.values())
            budget=min(cash,equity_open/4)
            shares=budget/(op*(1+base.BUY_COST))
            notional=shares*op; fee=notional*base.BUY_COST
            buy_fees+=fee; cash-=notional+fee
            positions[code]={"shares":shares,"capital":notional+fee,"entryDate":day,"last_close":op,"rankExitStreak":0}
        for code,pos in positions.items():
            f=prepared[code]["bydate"].get(day)
            if f: pos["last_close"]=f["row"]["close"]
        nav=cash+sum(pos["shares"]*pos["last_close"]*(1-base.SELL_COST) for pos in positions.values())
        equity.append(nav)
    if equity:
        for code,pos in list(positions.items()):
            notional=pos["shares"]*pos["last_close"]; fee=notional*base.SELL_COST
            sell_fees+=fee
            trade_returns.append(((notional-fee)/pos["capital"]-1)*100)
    stats=base.calc_stats(equity,trade_returns,len(equity)) if equity else {"totalReturnPct":None}
    stats.update({"trades":len(trade_returns),"portfolioSlots":4,
      "executionAudit":{"rawLimitChecks":raw_limit_checks,"fallbackLimitChecks":fallback_limit_checks,
        "blockedLimitUpBuys":blocked_limit_up_buys,"blockedLimitDownSells":blocked_limit_down_sells,
        "intradayHighLowLookaheadRemoved":True},
      "dateStart":dates[0] if dates else None,"dateEnd":dates[-1] if dates else None,
      "buyFeesPctInitial":round(buy_fees*100,4),"sellFeesPctInitial":round(sell_fees*100,4),
      "totalFeesPctInitial":round((buy_fees+sell_fees)*100,4)})
    return stats

def make_breadth_regime(prepared, min_coverage=70, bull_threshold=0.60, bear_threshold=0.40):
    # Broad-market proxy: fraction of eligible stocks closing above their own MA10.
    by_day={}
    for p in prepared.values():
        for row in p["rows"]:
            ma=row.get("ma10")
            if ma is None: continue
            d=date(row["date"])
            by_day.setdefault(d,[]).append(float(row["close"])>float(ma))
    dates=sorted(by_day)
    ratios={d:sum(by_day[d])/len(by_day[d]) for d in dates if len(by_day[d])>=min_coverage}
    valid_dates=sorted(ratios)
    labels={}
    for i,d in enumerate(valid_dates):
        if i==0:
            labels[d]="UNKNOWN"; continue
        today=ratios[d]; prior=ratios[valid_dates[i-1]]
        if today>=bull_threshold and prior>=bull_threshold: state="BULL"
        elif today<=bear_threshold and prior<=bear_threshold: state="BEAR"
        else: state="SIDEWAYS"
        labels[d]=state
    return labels,{"basis":"share of eligible stocks closing above own MA10","bullThreshold":bull_threshold,"bearThreshold":bear_threshold,"minCoverage":min_coverage,
      "days":len(labels),"start":valid_dates[0] if valid_dates else None,"end":valid_dates[-1] if valid_dates else None,
      "bull":sum(v=="BULL" for v in labels.values()),"bear":sum(v=="BEAR" for v in labels.values()),
      "sideways":sum(v=="SIDEWAYS" for v in labels.values())}

def combine_regimes(primary, breadth):
    labels={}
    dates=sorted(set(primary)&set(breadth))
    for d in dates:
        a=primary[d]; b=breadth[d]
        if a=="BULL" and b=="BULL": state="BULL"
        elif a=="BEAR" and b=="BEAR": state="BEAR"
        else: state="SIDEWAYS"
        labels[d]=state
    return labels,{"basis":"588110 MA10 and stock breadth must agree; disagreement maps to SIDEWAYS",
      "days":len(labels),"start":dates[0] if dates else None,"end":dates[-1] if dates else None,
      "bull":sum(v=="BULL" for v in labels.values()),"bear":sum(v=="BEAR" for v in labels.values()),
      "sideways":sum(v=="SIDEWAYS" for v in labels.values())}

def main():
    stock=json.loads(STOCK.read_text()); pool=json.loads(POOL.read_text()); etf=json.loads(ETF.read_text())
    items=[x for x in stock.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    assert len(items)==88 and stock.get("ok") is True and stock.get("valid")==88 and stock.get("fresh")==88 and stock.get("cached",0)==0 and not stock.get("unavailable"),"88只股票全历史认证失败"
    assert etf.get("ok") is True and len(etf.get("items",[]))==44 and etf.get("coverage",{}).get("valid")==44 and not etf.get("unavailable") and etf.get("asOf")==stock.get("asOf"),"44只ETF认证失败"
    universe={str(x["code"]) for x in items}
    if TECH&DEF or (TECH|DEF)-universe: raise RuntimeError("板块分类重复或超出正式池")
    labels10,audit10=make_regimes(etf,10)
    labels20,audit20=make_regimes(etf,20)
    labels50,audit50=make_regimes(etf,50)
    labels_by_period={10:labels10,20:labels20,50:labels50}
    regime_audit={"ma10":audit10,"ma20":audit20,"ma50":audit50}
    labels=labels10
    filt=base.V20_FILTERS[V20]
    original=(base.BUY_COST,base.SELL_COST)
    # Build all stock rows and raw V20 entry signals before cross-sectional ranking.
    prepared={}; candidate_scores={w:{} for w in (0.30,0.45,0.60,0.75)}; data_audit=[]
    target=stock.get("asOf")
    for item in items:
        code=str(item["code"]); bars=sorted(item.get("history") or [],key=lambda x:date(x.get("date")))
        dates0=[date(x.get("date")) for x in bars]
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
        if item.get("dataStatus"): reasons.append("cached_or_degraded_data")
        if len(bars)<260: reasons.append("history_below_260_sessions")
        if not dates0 or dates0[-1]!=target: reasons.append("not_current_common_session")
        if len(set(dates0))!=len(dates0) or dates0!=sorted(dates0): reasons.append("duplicate_or_unsorted_dates")
        for bar in bars:
            try:
                op,hi,lo,cl=(float(bar[k]) for k in ("open","high","low","close"))
                if min(op,hi,lo,cl)<=0 or hi<max(op,cl,lo) or lo>min(op,cl,hi):
                    raise ValueError("invalid_ohlc")
            except Exception:
                reasons.append("invalid_ohlc"); break
        if reasons:
            data_audit.append({"code":code,"status":"EXCLUDED","bars":len(bars),"reasons":sorted(set(reasons))})
            continue
        rows,_,_=study.build_rows(bars); buy,sell=base.build_trade_signals(rows)
        data_audit.append({"code":code,"status":"ELIGIBLE","bars":len(rows),"reasons":[]})
        closes=[float(x["close"]) for x in bars]
        bydate={}
        for i,row in enumerate(rows):
            d=date(row["date"])
            r20=(closes[i]/closes[i-20]-1)*100 if i>=20 else None
            r60=(closes[i]/closes[i-60]-1)*100 if i>=60 else None
            # Momentum components are point-in-time; weights are compared separately.
            score=(0.45*r20+0.55*r60) if r20 is not None and r60 is not None else None
            bydate[d]={"row":row,"r20":r20,"r60":r60,"score":score,"trend":bool(row.get("ma20") and row.get("ma60") and row["close"]>row["ma20"]>row["ma60"])}
        prepared[code]={"rows":rows,"buy":buy,"sell":sell,"bydate":bydate,"sector":"TECH" if code in TECH else "DEF" if code in DEF else "OTHER"}
        prev_close_bydate={date(rows[i]["date"]):float(rows[i-1]["close"]) if i>0 else None for i in range(len(rows))}
        prepared[code]["prevClose"]=prev_close_bydate
        # Rank every eligible member of the active sector universe each day,
        # not only stocks that happened to trigger an entry on that day.
        for i in range(1,len(rows)):
            signal_day=date(rows[i-1]["date"]); execution_day=date(rows[i]["date"])
            state=labels.get(signal_day,"UNKNOWN")
            sector=prepared[code]["sector"]
            allowed=(state=="SIDEWAYS" or state=="BULL" and sector=="TECH" or state=="BEAR" and sector=="DEF")
            feat=bydate.get(signal_day)
            if allowed and feat and feat["r20"] is not None and feat["r60"] is not None:
                for w in candidate_scores:
                    score=w*feat["r20"]+(1-w)*feat["r60"]
                    candidate_scores[w].setdefault(execution_day,[]).append((code,score,feat["trend"],state))
    breadth_labels,breadth_audit=make_breadth_regime(prepared)
    labels_by_period[0]=breadth_labels
    regime_audit["stock_breadth_ma10"]=breadth_audit
    breadth_bands={55:(0.55,0.45),58:(0.58,0.42),60:(0.60,0.40),62:(0.62,0.38),65:(0.65,0.35)}
    consensus_labels_by_band={}; consensus_ranks_by_band={}
    for band,(bull_th,bear_th) in breadth_bands.items():
        if band==60:
            band_breadth_labels=breadth_labels; band_breadth_audit=breadth_audit
        else:
            band_breadth_labels,band_breadth_audit=make_breadth_regime(prepared,70,bull_th,bear_th)
        band_labels,band_audit=combine_regimes(labels10,band_breadth_labels)
        consensus_labels_by_band[band]=band_labels
        labels_by_period[band]=band_labels
        regime_audit[f"588110_plus_breadth_consensus_{band}"]=dict(band_audit,breadth=band_breadth_audit)
    labels_by_period[1]=consensus_labels_by_band[60]
    for band,band_labels in consensus_labels_by_band.items():
        consensus_candidates={w:{} for w in (0.30,0.45,0.60,0.75)}
        for code,p in prepared.items():
            sector=p["sector"]
            for i in range(1,len(p["rows"])):
                signal_day=date(p["rows"][i-1]["date"]); execution_day=date(p["rows"][i]["date"])
                state=band_labels.get(signal_day,"UNKNOWN")
                allowed=(state=="SIDEWAYS" or state=="BULL" and sector=="TECH" or state=="BEAR" and sector=="DEF")
                feat=p["bydate"].get(signal_day)
                if allowed and feat and feat["r20"] is not None and feat["r60"] is not None:
                    for w in consensus_candidates:
                        score=w*feat["r20"]+(1-w)*feat["r60"]
                        consensus_candidates[w].setdefault(execution_day,[]).append((code,score,feat["trend"],state))
        by_weight={}
        for w,days in consensus_candidates.items():
            ranks={}
            for d,vals in days.items():
                ordered=sorted(vals,key=lambda x:(x[2],x[1]),reverse=True); n=len(ordered)
                for i,(code,score,trend,state) in enumerate(ordered):
                    ranks[(code,d)]={"rankPct":(i+1)/n,"score":score,"trend":trend,"state":state,"universe":n}
            by_weight[w]=ranks
        consensus_ranks_by_band[band]=by_weight
    # Daily percentile ranks across the full active-sector sleeve for each momentum weighting.
    ranks_by_weight={}
    for w,days in candidate_scores.items():
        ranks={}
        for d,vals in days.items():
            ordered=sorted(vals,key=lambda x:(x[2],x[1]),reverse=True)
            n=len(ordered)
            for i,(code,score,trend,state) in enumerate(ordered):
                ranks[(code,d)]={"rankPct":(i+1)/n,"score":score,"trend":trend,"state":state,"universe":n}
        ranks_by_weight[w]=ranks
    ranks=ranks_by_weight[0.45]
    variants=["V20_ALL","ROTATION_GATE","ROTATION_RS_TOP25","ROTATION_RS_TOP40","ROTATION_RS_TOP60","ROTATION_RS_TREND_TOP40"]
    portfolio_variants=["V20_ALL","ROTATION_GATE","ROTATION_MA20_GATE","ROTATION_MA50_GATE",
      "ROTATION_MA10_RS10","ROTATION_MA10_RS15","ROTATION_MA10_RS20","ROTATION_MA10_RS25","ROTATION_MA10_RS30","ROTATION_MA10_RS35","ROTATION_MA10_RS40","ROTATION_MA10_RS45","ROTATION_MA10_RS50","ROTATION_MA10_RS55","ROTATION_MA10_RS60","ROTATION_MA10_RS65","ROTATION_MA10_RS70","ROTATION_MA10_NEUTRAL_CASH","ROTATION_MA10_NEUTRAL_TECHDEF","ROTATION_MA10_RS30_W30","ROTATION_MA10_RS35_W30","ROTATION_MA10_RS40_W30",
      "ROTATION_MA10_RS30_W60","ROTATION_MA10_RS35_W60","ROTATION_MA10_RS40_W60",
      "ROTATION_MA10_RS30_W75","ROTATION_MA10_RS35_W75","ROTATION_MA10_RS40_W75",
      "ROTATION_BREADTH_GATE","ROTATION_BREADTH_NEUTRAL_CASH","ROTATION_BREADTH_NEUTRAL_TECHDEF",
      "ROTATION_CONSENSUS_GATE","ROTATION_CONSENSUS_NEUTRAL_CASH","ROTATION_CONSENSUS_NEUTRAL_TECHDEF",
      "ROTATION_CONSENSUS_NEUTRAL_CASH_RS25","ROTATION_CONSENSUS_NEUTRAL_CASH_RS35","ROTATION_CONSENSUS_NEUTRAL_CASH_RS45","ROTATION_CONSENSUS_NEUTRAL_CASH_RS50","ROTATION_CONSENSUS_NEUTRAL_CASH_RS52","ROTATION_CONSENSUS_NEUTRAL_CASH_RS54","ROTATION_CONSENSUS_NEUTRAL_CASH_RS55","ROTATION_CONSENSUS_NEUTRAL_CASH_RS56","ROTATION_CONSENSUS_NEUTRAL_CASH_RS58","ROTATION_CONSENSUS_NEUTRAL_CASH_RS60","ROTATION_CONSENSUS_NEUTRAL_CASH_RS65","ROTATION_CONSENSUS_NEUTRAL_CASH_RS70",
      "ROTATION_CONSENSUS_NEUTRAL_CASH_RS56_W30","ROTATION_CONSENSUS_NEUTRAL_CASH_RS57_W30","ROTATION_CONSENSUS_NEUTRAL_CASH_RS58_W30","ROTATION_CONSENSUS_NEUTRAL_CASH_RS59_W30","ROTATION_CONSENSUS_NEUTRAL_CASH_RS60_W30",
      "ROTATION_CONSENSUS_NEUTRAL_CASH_RS56_W45","ROTATION_CONSENSUS_NEUTRAL_CASH_RS57_W45","ROTATION_CONSENSUS_NEUTRAL_CASH_RS58_W45","ROTATION_CONSENSUS_NEUTRAL_CASH_RS59_W45","ROTATION_CONSENSUS_NEUTRAL_CASH_RS60_W45",
      "ROTATION_CONSENSUS_NEUTRAL_CASH_RS56_W60","ROTATION_CONSENSUS_NEUTRAL_CASH_RS57_W60","ROTATION_CONSENSUS_NEUTRAL_CASH_RS58_W60","ROTATION_CONSENSUS_NEUTRAL_CASH_RS59_W60","ROTATION_CONSENSUS_NEUTRAL_CASH_RS60_W60",
      "ROTATION_CONSENSUS_NEUTRAL_CASH_RS56_W75","ROTATION_CONSENSUS_NEUTRAL_CASH_RS57_W75","ROTATION_CONSENSUS_NEUTRAL_CASH_RS58_W75","ROTATION_CONSENSUS_NEUTRAL_CASH_RS59_W75","ROTATION_CONSENSUS_NEUTRAL_CASH_RS60_W75",
      "ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS56_W30","ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS58_W30","ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS60_W30","ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS56_W45","ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS58_W45","ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS60_W45",
      "ROTATION_CONSENSUS_B58_NEUTRAL_CASH_RS56_W30","ROTATION_CONSENSUS_B58_NEUTRAL_CASH_RS58_W30","ROTATION_CONSENSUS_B58_NEUTRAL_CASH_RS60_W30","ROTATION_CONSENSUS_B58_NEUTRAL_CASH_RS56_W45","ROTATION_CONSENSUS_B58_NEUTRAL_CASH_RS58_W45","ROTATION_CONSENSUS_B58_NEUTRAL_CASH_RS60_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30","ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS58_W30","ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS60_W30","ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W45","ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS58_W45","ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS60_W45",
      "ROTATION_CONSENSUS_B62_NEUTRAL_CASH_RS56_W30","ROTATION_CONSENSUS_B62_NEUTRAL_CASH_RS58_W30","ROTATION_CONSENSUS_B62_NEUTRAL_CASH_RS60_W30","ROTATION_CONSENSUS_B62_NEUTRAL_CASH_RS56_W45","ROTATION_CONSENSUS_B62_NEUTRAL_CASH_RS58_W45","ROTATION_CONSENSUS_B62_NEUTRAL_CASH_RS60_W45",
      "ROTATION_CONSENSUS_B65_NEUTRAL_CASH_RS56_W30","ROTATION_CONSENSUS_B65_NEUTRAL_CASH_RS58_W30","ROTATION_CONSENSUS_B65_NEUTRAL_CASH_RS60_W30","ROTATION_CONSENSUS_B65_NEUTRAL_CASH_RS56_W45","ROTATION_CONSENSUS_B65_NEUTRAL_CASH_RS58_W45","ROTATION_CONSENSUS_B65_NEUTRAL_CASH_RS60_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS56_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS56_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS58_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_CASH_RS58_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_ALL_RS56_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_ALL_RS56_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_ALL_RS58_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_ALL_RS58_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECHDEF_RS56_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECHDEF_RS56_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECHDEF_RS58_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECHDEF_RS58_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECH_RS56_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECH_RS56_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECH_RS58_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_TECH_RS58_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_DEF_RS56_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_DEF_RS56_W45",
      "ROTATION_CONSENSUS_B55_NEUTRAL_DEF_RS58_W30",
      "ROTATION_CONSENSUS_B55_NEUTRAL_DEF_RS58_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS58_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS58_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_ALL_RS56_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_ALL_RS56_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_ALL_RS58_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_ALL_RS58_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECHDEF_RS56_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECHDEF_RS56_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECHDEF_RS58_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECHDEF_RS58_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECH_RS56_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECH_RS56_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECH_RS58_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_TECH_RS58_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_DEF_RS56_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_DEF_RS56_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_DEF_RS58_W30",
      "ROTATION_CONSENSUS_B60_NEUTRAL_DEF_RS58_W45",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30_EXIT_REGIME",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30_EXIT_RANK",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30_EXIT_REGIME_RANK",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30_EXIT_RANK2",
      "ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30_EXIT_REGIME_RANK2"
    ]
    buckets={(v,c,"full"):[] for v in variants for c in COSTS}
    audit=[]; eligible=0; errors=[]
    for code,p in prepared.items():
        rows=p["rows"]; buy=p["buy"]; sell=p["sell"]; filt_buy={}
        for day,cands in buy.items():
            signal_day=date(cands[0]["date"])
            state=labels.get(signal_day,"UNKNOWN"); sector=p["sector"]
            allowed=(state=="SIDEWAYS" or state=="BULL" and sector=="TECH" or state=="BEAR" and sector=="DEF")
            if allowed and cands:
                filt_buy[day]=cands
        split=max(1,len(rows)-1)
        variants_buy={"V20_ALL":buy,"ROTATION_GATE":filt_buy}
        for name,threshold in (("ROTATION_RS_TOP25",.25),("ROTATION_RS_TOP40",.40),("ROTATION_RS_TOP60",.60),("ROTATION_RS_TREND_TOP40",.40)):
            selected={}
            for day,cands in filt_buy.items():
                rk=ranks.get((code,date(day)))
                if rk and rk["rankPct"]<=threshold and (name!="ROTATION_RS_TREND_TOP40" or rk["trend"]):
                    selected[day]=cands
            variants_buy[name]=selected
        try:
            for cost in COSTS:
                base.BUY_COST=original[0]*cost; base.SELL_COST=original[1]*cost
                for v in variants:
                    res=grid.simulate(rows,code,filt,(variants_buy[v],sell),0,0,split)
                    buckets[(v,cost,"full")].append(res.get("full"))
            eligible+=1; audit.append({"code":code,"status":"ELIGIBLE","sector":p["sector"],"bars":len(rows)})
        except Exception as e:
            errors.append({"code":code,"error":str(e)}); audit.append({"code":code,"status":"ERROR","error":str(e)})
    base.BUY_COST,base.SELL_COST=original
    results=[]
    for v in variants:
        for cost in COSTS:
            results.append({"variant":v,"costMultiplier":cost,"full":agg(buckets[(v,cost,"full")],"full")})
    eligible_codes=set(prepared)
    all_label_dates=set().union(*(set(x) for x in labels_by_period.values()))
    shared_start=max(min(x) for x in labels_by_period.values() if x)
    common_dates=sorted({d for p in prepared.values() for d in p["bydate"] if d in all_label_dates and d>=shared_start})
    portfolio_results=[{"variant":v,"portfolio":run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks_by_band,filt,v,common_dates)} for v in portfolio_variants]
    report={"version":"stock-sector-rotation-multiround.12","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),"dataAsOf":stock.get("asOf"),
      "universe":{"requested":88,"eligible":eligible,"excluded":88-eligible,"errors":len(errors),"tech":len(eligible_codes&TECH),"defensive":len(eligible_codes&DEF),"other":len(eligible_codes-TECH-DEF)},
      "marketRegimes":regime_audit,"method":{"entry":"V20 MA10 confirmation and original exits; next-session open execution","rotation":"Compare 588110 MA10/MA20/MA50 two-close regimes with broad stock breadth (>=60% of eligible stocks above own MA10 for two sessions = BULL; <=40% = BEAR); also test consensus where 588110 and breadth must agree, otherwise SIDEWAYS; BULL permits TECH, BEAR permits DEF; signal-day close, next-session open execution","crossSectionalRank":"Rank the full eligible active-sector sleeve daily using 20/60-day momentum weights of 30/70, 45/55, 60/40, or 75/25; trend confirmation breaks ties; apply percentile filters only to MA10-confirmed entry signals; no future data","variants":portfolio_variants,"stockLevelVariants":variants,"thresholds":list(THRESHOLDS),"rounds":["MA10 regime baseline","MA20 regime threshold","MA50 regime threshold","MA10 plus full-sleeve cross-sectional momentum percentile grid top10 through top70 in 5-point steps","MA10 neutral all/cash/tech+defensive","broad stock breadth versus 588110 regime","compare 20-day/60-day momentum weights around the 35% selection threshold","require 588110 and stock breadth to agree before directional sector switching","consensus regime breadth confirmation threshold grid 55/45, 58/42, 60/40, 62/38, 65/35; test MA10 confirmation with relative-strength top56/top58/top60 and 20/60-day momentum weights 30/70 and 45/55; compare neutral-state cash, all-sector, tech+defensive, tech-only and defensive-only policies under 55/45 and 60/40 breadth consensus"],"selectionTiming":"All market state and momentum ranks use the confirmed signal-day close; next-session open execution; no future execution-day close is used","costModel":"Normal transaction cost only; buy and sell costs use the existing base configuration","aggregation":"Cross-stock median plus four-slot equal-capital portfolio on the common 588110 history window; research only","limitations":["Current selected-stock universe survivorship bias","Sector membership is fixed by current classification","Momentum ranks are within daily entry candidates, not a live investable pooled portfolio"]},
      "results":results,"portfolioResults":portfolio_results,"errors":errors,"stockAudit":data_audit,"calculationAudit":audit,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"universe":report["universe"],"marketRegimes":regime_audit,"results":results,"portfolioResults":portfolio_results},ensure_ascii=False),flush=True)
    if eligible<70 or errors: raise RuntimeError("严格OHLC认证后有效股票不足70只或存在计算错误")
if __name__=="__main__":main()
