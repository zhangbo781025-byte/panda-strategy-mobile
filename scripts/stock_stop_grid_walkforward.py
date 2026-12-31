#!/usr/bin/env python3
"""Chronological grid search for stock stop parameters; OOS is report-only."""
import datetime as dt, json, math, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"stock-stop-grid-walkforward.json"
V20_NAME="V20_R01_T01_W01_S0.40"
SPLIT=0.70
INITIAL_LEVELS=(0,2.0,2.5,3.0,3.5,4.0,4.5,5.0)
TRAIL_LEVELS=(0,4.0,5.0,6.0,6.5,7.0,8.0,9.0,10.0)

def metric(eq,trades):
    if not eq: return None
    normalized=[x/eq[0] for x in eq]
    return base.calc_stats(normalized,trades,len(normalized))

def simulate(rows, code, filt, signals, initial_pct, trailing_pct, split_idx):
    buy_exec,sell_exec=signals
    limit_pct=0.195 if str(code).startswith(("300","688")) else 0.095
    cash=1.0; shares=0.0; active=None; eq=[]; trades=[]
    pending_exit=False; pending_stop=False; peak_close=None
    triggers=executions=blocked_down=missing_open=0
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open"))
        except (TypeError,ValueError): op=0.0
        prev_close=rows[i-1]["close"] if i else None
        if active and (day in sell_exec or pending_exit or pending_stop):
            if op<=0 or prev_close is None:
                missing_open+=1; pending_exit=True
            else:
                lower=prev_close*(1-limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked_down=(op<=lower*1.001 and high<=lower*1.001 and low>=lower*0.999)
                if locked_down:
                    blocked_down+=1; pending_exit=True
                else:
                    reason="stop" if pending_stop else ("ma10" if day in sell_exec else "pending_exit")
                    proceeds=shares*op*(1-base.SELL_COST)
                    trades.append({"entryDate":active["entryDate"],"exitDate":day,
                                   "netReturnPct":(proceeds/active["entryCapital"]-1)*100,"exitReason":reason})
                    cash+=proceeds; shares=0.0; active=None; sold=True
                    if pending_stop: executions+=1
                    pending_exit=False; pending_stop=False; peak_close=None
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates and filt(candidates[0]):
                if op<=0 or prev_close is None: missing_open+=1
                else:
                    upper=prev_close*(1+limit_pct)
                    high=float(row["bar"].get("high") or row["close"])
                    low=float(row["bar"].get("low") or row["close"])
                    locked_up=(op>=upper*0.999 and low>=upper*0.999 and high<=upper*1.001)
                    if not locked_up:
                        capital=cash
                        shares=cash/(op*(1+base.BUY_COST))
                        active={"entryCapital":capital,"entryDate":day,"entryPrice":op}
                        cash=0.0; peak_close=op
        nav=cash+(shares*row["close"]*(1-base.SELL_COST) if active else 0.0)
        eq.append(nav)
        if active and (initial_pct>0 or trailing_pct>0):
            peak_close=max(peak_close or active["entryPrice"],row["close"])
            initial=active["entryPrice"]*(1-initial_pct/100) if initial_pct>0 else -float("inf")
            trailing=peak_close*(1-trailing_pct/100) if trailing_pct>0 else -float("inf")
            if row["close"]<=max(initial,trailing) and not pending_stop:
                pending_stop=True; triggers+=1
    if active and rows:
        last=rows[-1]; proceeds=shares*last["close"]*(1-base.SELL_COST)
        trades.append({"entryDate":active["entryDate"],"exitDate":last["date"],
                       "netReturnPct":(proceeds/active["entryCapital"]-1)*100,"exitReason":"end_of_data"})
    if not eq: return None
    split_idx=max(1,min(split_idx,len(eq)-1)); split_date=rows[split_idx]["date"]
    is_trades=[x["netReturnPct"] for x in trades if x["exitDate"]<split_date]
    oos_trades=[x["netReturnPct"] for x in trades if x["entryDate"]>=split_date and x["exitDate"]>=split_date]
    is_stats=metric(eq[:split_idx],is_trades)
    start_nav=eq[split_idx-1]
    oos_eq=[x/start_nav for x in eq[split_idx:]]
    oos_stats=base.calc_stats(oos_eq,oos_trades,len(oos_eq))
    full_stats=base.calc_stats(eq,[x["netReturnPct"] for x in trades],len(eq))
    return {"inSample":is_stats,"outOfSample":oos_stats,"full":full_stats,
            "trades":len(trades),"stopTriggers":triggers,"stopExecutions":executions,
            "blockedLimitDown":blocked_down,"missingOpen":missing_open,"splitDate":split_date}

def aggregate(rows, field):
    vals=[x[field] for x in rows if x and x.get(field)]
    keys=("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct","profitFactor")
    out={"stocks":len(vals),"trades":sum(x.get("trades",0) for x in vals)}
    for k in keys:
        a=[x[k] for x in vals if x.get(k) is not None]
        out["median_"+k]=round(statistics.median(a),3 if k in ("sharpe","profitFactor") else 2) if a else None
    return out

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8"))
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    if len(items)!=88 or raw.get("ok") is not True or raw.get("poolCount")!=88 or raw.get("valid")!=88 or raw.get("fresh")!=88 or raw.get("cached",0)!=0 or raw.get("unavailable"):
        raise RuntimeError("88-stock fresh data certification failed; refusing to backtest")
    filt=base.V20_FILTERS[V20_NAME]
    grid=[(i,t) for i in INITIAL_LEVELS for t in TRAIL_LEVELS if i or t]
    per_variant={f"I{i:g}_T{t:g}":[] for i,t in grid}
    audits=[]; eligible=0
    for item in items:
        code=str(item["code"])
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        if item.get("adjustment")!="前复权" or item.get("dataStatus") or len(bars)<260:
            audits.append({"code":code,"status":"EXCLUDED","bars":len(bars)}); continue
        try:
            rows,_,_=study.build_rows(bars)
            split=max(1,min(len(rows)-1,int(len(rows)*SPLIT)))
            signals=base.build_trade_signals(rows)
            for initial,trail in grid:
                key=f"I{initial:g}_T{trail:g}"
                per_variant[key].append(simulate(rows,code,filt,signals,initial,trail,split))
            eligible+=1
            audits.append({"code":code,"status":"ELIGIBLE","bars":len(rows),"splitDate":rows[split]["date"]})
        except Exception as exc:
            audits.append({"code":code,"status":"ERROR","error":str(exc)})
    variants=[]
    for key,values in per_variant.items():
        initial,trail=map(float,key.replace("I","").replace("_T"," ").split())
        variants.append({"id":key,"initialStopPct":initial,"trailingStopPct":trail,
          "inSample":aggregate(values,"inSample"),"outOfSample":aggregate(values,"outOfSample"),
          "full":aggregate(values,"full"),
          "medianStopTriggers":round(statistics.median([x["stopTriggers"] for x in values if x]),1) if values else 0,
          "medianStopExecutions":round(statistics.median([x["stopExecutions"] for x in values if x]),1) if values else 0})
    # Selection is strictly in-sample. OOS metrics are disclosed only for the preselected leaders.
    ranked=sorted(variants,key=lambda x:(x["inSample"].get("median_sharpe") if x["inSample"].get("median_sharpe") is not None else -999,
                                         x["inSample"].get("median_totalReturnPct") or -999),reverse=True)
    top_sharpe=[x["id"] for x in ranked[:10]]
    top_return=[x["id"] for x in sorted(variants,key=lambda x:x["inSample"].get("median_totalReturnPct") if x["inSample"].get("median_totalReturnPct") is not None else -999,reverse=True)[:10]]
    report={"version":"stock-stop-grid-walkforward.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"universe":{"requested":88,"eligible":eligible,
      "excluded":sum(x["status"]=="EXCLUDED" for x in audits),"errors":sum(x["status"]=="ERROR" for x in audits)},
      "method":{"entry":"V20_R01_T01_W01_S0.40; confirmed MA10; next-session open",
      "normalExit":"Two consecutive closes below MA10; next-session open",
      "initialStop":"Close <= entry price * (1 - initialStopPct); next-session open",
      "trailingStop":"Track highest daily close since entry; close <= peak close * (1 - trailingStopPct); next-session open",
      "combinedStop":"If both enabled, trigger at the higher of the initial and trailing stop lines; locked limit-down delays exit",
      "costs":{"buy":base.BUY_COST,"sell":base.SELL_COST,"commissionEachSide":0.00025,"transferEachSide":0.00001,"stampDutySell":0.0005,"slippageEachSide":0.001},
      "walkForward":"Per-stock chronological first 70% IS / final 30% OOS. All parameter ranking uses IS only; OOS is not used for selection.",
      "grid":{"initialStopPct":list(INITIAL_LEVELS),"trailingStopPct":list(TRAIL_LEVELS),"variants":len(grid)},
      "universeUnit":"Per-stock capital-normalized equity curves; cross-stock medians, not a pooled portfolio.",
      "signalCache":"MA10 buy/sell execution dates built once per stock and reused across all parameter variants."},
      "selection":{"rankedBy":"IS median Sharpe, tie-break IS median total return","top10SharpeByIS":top_sharpe,"top10ReturnByIS":top_return},
      "variants":variants,"stockAudit":audits,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"universe":report["universe"],
      "top10SharpeByIS":[{"id":x["id"],"is":x["inSample"],"oos":x["outOfSample"]} for x in ranked[:10]],
      "top10ReturnByIS":[{"id":x["id"],"is":x["inSample"],"oos":x["outOfSample"]} for x in sorted(variants,key=lambda x:x["inSample"].get("median_totalReturnPct") if x["inSample"].get("median_totalReturnPct") is not None else -999,reverse=True)[:10]]},ensure_ascii=False),flush=True)
    if eligible<50 or report["universe"]["errors"]:
        raise RuntimeError("Insufficient eligible stocks or per-stock errors")

if __name__=="__main__": main()
