#!/usr/bin/env python3
"""Verify the desktop's actual 3.5% initial + 6.5% peak-close trailing stop."""
import datetime as dt, json, math, statistics
from pathlib import Path
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"stock-pool-data.json"
OUT=ROOT/"actual-35-initial-65-trailing-stop-validation.json"
V20_NAME="V20_R01_T01_W01_S0.40"
SPLIT=0.70

def summarize(eq, trades, bars):
    return base.calc_stats(eq, trades, bars)

def simulate(rows, code, filt, mode, split_idx):
    buy_exec,sell_exec=base.build_trade_signals(rows)
    limit_pct=0.195 if str(code).startswith(("300","688")) else 0.095
    cash=1.0; shares=0.0; active=None; eq=[]; trades=[]
    stop_triggers=stop_exits=blocked_down=missing_open=0
    pending_exit=False; pending_stop=False; peak_close=None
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
                    net=(proceeds/active["entryCapital"]-1)*100
                    trades.append({"entryDate":active["entryDate"],"exitDate":day,"netReturnPct":net,"exitReason":reason})
                    cash+=proceeds; shares=0.0; active=None; sold=True
                    if pending_stop: stop_exits+=1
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
        if active:
            peak_close=max(peak_close or active["entryPrice"],row["close"])
            initial=active["entryPrice"]*0.965 if mode in ("initial_35","combined_35_65") else -float("inf")
            trailing=peak_close*0.935 if mode in ("trailing_65","combined_35_65") else -float("inf")
            threshold=max(initial,trailing)
            if row["close"]<=threshold and not pending_stop:
                pending_stop=True; stop_triggers+=1
    if active and rows:
        last=rows[-1]; proceeds=shares*last["close"]*(1-base.SELL_COST)
        trades.append({"entryDate":active["entryDate"],"exitDate":last["date"],
                       "netReturnPct":(proceeds/active["entryCapital"]-1)*100,"exitReason":"end_of_data"})
    if not eq: return None
    full=summarize(eq,[x["netReturnPct"] for x in trades],len(rows))
    split_idx=max(1,min(split_idx,len(eq)-1))
    start_nav=eq[split_idx-1]
    oos_eq=[x/start_nav for x in eq[split_idx:]]
    split_date=rows[split_idx]["date"]
    oos_trades=[x["netReturnPct"] for x in trades if x["entryDate"]>=split_date]
    oos=summarize(oos_eq,oos_trades,len(oos_eq))
    return {"full":full,"oos":oos,"stopTriggers":stop_triggers,"stopExecutions":stop_exits,
            "blockedLimitDown":blocked_down,"missingOpen":missing_open,"splitDate":split_date,
            "trades":len(trades)}

def median_metrics(results, key):
    vals=[x[key] for x in results if x and x[key]]
    fields=("totalReturnPct","annualizedReturnPct","maxDrawdownPct","sharpe","winRatePct")
    out={"stocks":len(vals),"trades":sum(x.get("trades",0) for x in vals)}
    for f in fields:
        v=[x.get(f) for x in vals if x.get(f) is not None]
        out["median_"+f]=round(statistics.median(v),3 if f=="sharpe" else 2) if v else None
    return out

def main():
    raw=json.loads(SRC.read_text(encoding="utf-8"))
    items=[x for x in raw.get("items",[]) if x.get("type")=="stock" and x.get("pool")=="user"]
    if len(items)!=88 or raw.get("ok") is not True or raw.get("poolCount")!=88 or raw.get("valid")!=88 or raw.get("fresh")!=88 or raw.get("cached",0)!=0 or raw.get("unavailable"):
        raise RuntimeError("88-stock fresh data certification failed; refusing to backtest")
    filt=base.V20_FILTERS[V20_NAME]
    modes=("no_stop","initial_35","trailing_65","combined_35_65")
    results={m:[] for m in modes}; audit=[]; eligible=0
    for item in items:
        code=str(item["code"])
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_qfq")
        if item.get("dataStatus"): reasons.append("degraded_data")
        if len(bars)<260: reasons.append("short_history")
        if len(bars)<260 or reasons:
            audit.append({"code":code,"name":item.get("name"),"bars":len(bars),"status":"EXCLUDED","reasons":reasons})
            continue
        try:
            rows,_,_=study.build_rows(bars)
            split=max(1,min(len(rows)-1,int(len(rows)*SPLIT)))
            per={}
            for mode in modes:
                per[mode]=simulate(rows,code,filt,mode,split)
                results[mode].append(per[mode])
            eligible+=1
            audit.append({"code":code,"name":item.get("name"),"bars":len(bars),"status":"ELIGIBLE",
                          "splitDate":rows[split]["date"],"fullHistoryStart":rows[0]["date"],"asOf":rows[-1]["date"]})
        except Exception as e:
            audit.append({"code":code,"name":item.get("name"),"bars":len(bars),"status":"ERROR","error":str(e)})
    summaries={m:{"full":median_metrics(v,"full"),"outOfSample":median_metrics(v,"oos"),
                   "medianStopTriggers":round(statistics.median([x["stopTriggers"] for x in v if x]),1) if any(v) else 0,
                   "medianStopExecutions":round(statistics.median([x["stopExecutions"] for x in v if x]),1) if any(v) else 0}
               for m,v in results.items()}
    report={"version":"actual-35-65-stop-validation.1","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"universe":{"requested":88,"eligible":eligible,
      "excluded":sum(x["status"]=="EXCLUDED" for x in audit),"errors":sum(x["status"]=="ERROR" for x in audit)},
      "method":{"entry":"V20_R01_T01_W01_S0.40 confirmed MA10; next-session open",
      "normalExit":"Two consecutive closes below MA10; next-session open",
      "initialStop":"Close <= entry price * 0.965; execute next session open",
      "trailingStop":"Track highest daily close since entry; close <= peak close * 0.935; execute next session open",
      "combinedRule":"Trigger when close <= max(entry*0.965, highest_close_since_entry*0.935); pending stop exits next open, actual gap price, locked limit-down delayed",
      "costs":{"buy":base.BUY_COST,"sell":base.SELL_COST,"commissionEachSide":0.00025,"transferEachSide":0.00001,"stampDutySell":0.0005,"slippageEachSide":0.001},
      "walkForward":"Chronological first 70% in-sample / final 30% out-of-sample per stock; indicators retain past history; no parameter tuning on OOS",
      "variants":list(modes),"unit":"Per-stock capital-normalized equity curves; cross-stock medians, not pooled portfolio."},
      "summary":summaries,"stockAudit":audit,"status":"RESEARCH_ONLY"}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"universe":report["universe"],"summary":summaries},ensure_ascii=False),flush=True)
    if eligible<50 or report["universe"]["errors"]:
        raise RuntimeError("Insufficient eligible stocks or per-stock errors; report is diagnostic only")

if __name__=="__main__": main()
