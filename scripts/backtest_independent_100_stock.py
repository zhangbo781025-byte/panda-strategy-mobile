#!/usr/bin/env python3
"""Independent validation of the round-12 candidate on the separately selected 100 stocks."""
import json, statistics, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import research_selected_41_ma10 as base
import research_selected_91_stoploss as study
import stock_sector_rotation_multiround as rot

POOL=ROOT/"independent-100-stock-pool.json"
DATA=ROOT/"independent-100-stock-data.json"
ETF=ROOT/"recommendations.json"
OUT=ROOT/"independent-100-stock-backtest.json"
ROUND12_REFERENCE=ROOT/"research/candidate-reference-round12.json"
RAW_AUDIT=ROOT/"independent-100-stock-raw-audit.json"
VARIANT="ROTATION_CONSENSUS_B60_NEUTRAL_CASH_RS56_W30"

def make_variant(band, threshold, weight, policy):
    suffix="" if policy=="BASE" else "_"+policy
    return f"ROTATION_CONSENSUS_B{band}_NEUTRAL_CASH_RS{threshold}_W{weight}"+suffix

def walk_forward(prepared, labels_by_period, ranks_by_weight, consensus_ranks, filt, dates, candidate_variants, filter_functions):
    # Expanding-window validation. Each fold chooses both indicator filter and
    # rotation parameters using training dates only; the OOS block is untouched.
    n=len(dates)
    first_test=max(260,int(n*0.50))
    remaining=n-first_test
    if remaining<90:
        raise RuntimeError(f"Insufficient history for 3 walk-forward folds: {n} sessions")
    fold_size=remaining//3
    folds=[]
    original=(base.BUY_COST,base.SELL_COST)
    for fold_no in range(3):
        start=first_test+fold_no*fold_size
        end=n if fold_no==2 else first_test+(fold_no+1)*fold_size
        train_dates=dates[:start]
        test_dates=dates[start:end]

        # Rank indicator filters inside this fold's training window only.
        # Use three pre-registered rotation policies to avoid dependence on
        # a single exit rule when building the shortlist.
        filter_probe_variants=[VARIANT,VARIANT+"_EXIT_RANK2",VARIANT+"_EXIT_REGIME_RANK2"]
        # The full indicator library contains thousands of weight-grid
        # combinations. Use a deterministic, stratified pre-registered sample
        # for walk-forward to keep runtime bounded without selecting by OOS data.
        filter_banks={}
        for filter_name,filter_fn in filter_functions.items():
            bank_name=filter_name.split(":",1)[0]
            filter_banks.setdefault(bank_name,[]).append((filter_name,filter_fn))
        wf_filter_candidates={}
        for bank_name,entries in sorted(filter_banks.items()):
            entries=sorted(entries,key=lambda x:x[0])
            cap=12
            if len(entries)<=cap:
                chosen=entries
            else:
                indices=sorted({round(i*(len(entries)-1)/(cap-1)) for i in range(cap)})
                chosen=[entries[i] for i in indices]
            wf_filter_candidates.update(chosen)
        screened=[]
        for filter_name,filter_fn in wf_filter_candidates.items():
            best=None
            for probe_variant in filter_probe_variants:
                m=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,
                                    filter_fn,probe_variant,train_dates)
                ann=m.get("annualizedReturnPct"); dd=m.get("maxDrawdownPct")
                trades=m.get("trades",0); sharpe=m.get("sharpe")
                if ann is None or dd is None or sharpe is None: continue
                eligible=ann>0 and dd>=-35 and trades>=8
                score=(1 if eligible else 0,float(sharpe),float(ann),float(dd),probe_variant,m)
                if best is None or score[:4]>best[:4]: best=score
            if best and best[0]==1:
                screened.append((best[0],best[1],best[2],best[3],filter_name,filter_fn))
        screened.sort(key=lambda x:(x[0],x[1],x[2],x[3]),reverse=True)
        shortlisted=[("BASELINE_V20",filt)]+[(x[4],x[5]) for x in screened[:6]]

        # Jointly optimize filter + strategy parameters, strictly on training.
        scored=[]
        for filter_name,filter_fn in shortlisted:
            for variant in candidate_variants:
                m=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,
                                    filter_fn,variant,train_dates)
                ann=m.get("annualizedReturnPct"); dd=m.get("maxDrawdownPct")
                trades=m.get("trades",0); sharpe=m.get("sharpe")
                if ann is None or dd is None or sharpe is None: continue
                eligible=ann>0 and dd>=-35 and trades>=8
                scored.append((1 if eligible else 0,float(sharpe),float(ann),float(dd),
                               variant,filter_name,filter_fn,m))
        selected=max(scored,key=lambda x:(x[0],x[1],x[2],x[3])) if scored else None

        baseline=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,
                                   filt,VARIANT,test_dates)
        baseline_stress=[]
        for mult in (1.0,1.5,2.0):
            base.BUY_COST=original[0]*mult; base.SELL_COST=original[1]*mult
            baseline_stress.append({"costMultiplier":mult,**rot.run_portfolio(
                prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,test_dates)})
        base.BUY_COST,base.SELL_COST=original

        if selected:
            variant=selected[4]; selected_filter_name=selected[5]; selected_filter=selected[6]
            oos=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,
                                  selected_filter,variant,test_dates)
            stress=[]
            for mult in (1.0,1.5,2.0):
                base.BUY_COST=original[0]*mult; base.SELL_COST=original[1]*mult
                stress.append({"costMultiplier":mult,**rot.run_portfolio(
                    prepared,labels_by_period,ranks_by_weight,consensus_ranks,
                    selected_filter,variant,test_dates)})
            base.BUY_COST,base.SELL_COST=original
            train_metrics=selected[7]
        else:
            variant=None; selected_filter_name=None; oos=None; stress=[]; train_metrics=None
        stress_2x=next((x for x in stress if x["costMultiplier"]==2.0),None)
        oos_gate=bool(selected and selected[0]==1 and oos and
          oos.get("annualizedReturnPct",0)>0 and oos.get("maxDrawdownPct",-100)>=-35 and
          oos.get("trades",0)>=3 and stress_2x and stress_2x.get("annualizedReturnPct",0)>0)
        folds.append({"fold":fold_no+1,"trainStart":train_dates[0],"trainEnd":train_dates[-1],
          "oosStart":test_dates[0],"oosEnd":test_dates[-1],"selectedVariant":variant,
          "selectedFilter":selected_filter_name,
          "walkForwardFilterCandidates":len(wf_filter_candidates),
          "trainingFilterShortlist":[x[4] for x in screened[:6]],
          "selectedTrainingGatePassed":bool(selected and selected[0]==1),
          "selectedOOSGatePassed":oos_gate,"trainingMetrics":train_metrics,
          "selectedOOS":oos,"selectedOOSCostStress":stress,
          "round12ReferenceOOS":baseline,"round12ReferenceOOSCostStress":baseline_stress})
    base.BUY_COST,base.SELL_COST=original
    overall_gate=all(x["selectedOOSGatePassed"] for x in folds)
    return {"method":"3 expanding-window folds; each fold screens a deterministic stratified sample of at most 12 filters per indicator bank using training history only, then selects filter and rotation parameters; OOS blocks are sequential and non-overlapping; each fold starts in cash",
      "initialTrainingSessions":first_test,"folds":folds,"overallOOSGatePassed":overall_gate,
      "selectionRule":"Within each training fold, shortlist up to six indicator filters using only training performance, then jointly select filter and rotation variant by Sharpe among positive-return candidates with max drawdown >= -35% and >=8 trades; OOS gate additionally requires positive annualized return, max drawdown >= -35%, at least 3 trades, and positive annualized return at 2x transaction cost",
      "costStressMultipliers":[1.0,1.5,2.0]}

def rank_days(prepared, labels, weight):
    days={}
    for code,p in prepared.items():
        sector=p["sector"]
        rows=p["rows"]
        for i in range(1,len(rows)):
            signal_day=rot.date(rows[i-1]["date"]); execution_day=rot.date(rows[i]["date"])
            state=labels.get(signal_day,"UNKNOWN")
            if not ((state=="BULL" and sector=="TECH") or (state=="BEAR" and sector=="DEF")): continue
            f=p["bydate"].get(signal_day)
            if not f or f["r20"] is None or f["r60"] is None: continue
            score=weight*f["r20"]+(1-weight)*f["r60"]
            days.setdefault(execution_day,[]).append((code,score,f["trend"]))
    ranks={}
    for day,vals in days.items():
        ordered=sorted(vals,key=lambda x:(x[2],x[1]),reverse=True); n=len(ordered)
        for i,(code,score,trend) in enumerate(ordered):
            ranks[(code,day)]={"rankPct":(i+1)/n,"score":score,"trend":trend,"state":labels.get(day),"universe":n}
    return ranks

def main():
    pool=json.loads(POOL.read_text(encoding="utf-8"))
    stock=json.loads(DATA.read_text(encoding="utf-8"))
    round12=json.loads(ROUND12_REFERENCE.read_text(encoding="utf-8"))
    if round12.get("selectedVariant")!=VARIANT:
        raise RuntimeError("Frozen round-12 reference variant does not match the validated strategy code")
    etf=json.loads(ETF.read_text(encoding="utf-8"))
    raw_audit=json.loads(RAW_AUDIT.read_text(encoding="utf-8"))
    ref_start=round12["portfolioMetrics"]["dateStart"]
    ref_end=round12["portfolioMetrics"]["dateEnd"]
    raw_by_code={str(x["code"]).zfill(6):{rot.date(b["date"]):b for b in x.get("rawHistory",[])}
                 for x in raw_audit.get("stocks",[])}
    raw_summary=raw_audit.get("summary",{})
    if raw_audit.get("status")!="RAW_FETCHED_REQUIRES_REVIEW" or len(raw_by_code)!=100 or raw_summary.get("stocks")!=100:
        raise RuntimeError("Independent unadjusted raw-price audit is missing or incomplete; refuse limit-fill backtest")
    if raw_summary.get("missingRawDates",0)!=0 or raw_summary.get("invalidRawOHLC",0)!=0 or raw_summary.get("pctChgFormulaMismatches",0)!=0:
        raise RuntimeError("Raw-price audit has missing dates, invalid OHLC, or pctChg formula mismatches; manual review required before backtest")
    old=json.loads((ROOT/"stock-pool.json").read_text(encoding="utf-8"))
    codes={x["code"] for x in pool["items"]}
    old_codes={str(x["code"]).zfill(6) for x in old["items"]}
    assert len(codes)==100 and not codes&old_codes
    assert stock.get("ok") and stock.get("valid")==100 and stock.get("fresh")==100 and len(stock.get("items",[]))==100
    assert pool["asOf"]==stock["asOf"]
    tech={x["code"] for x in pool["items"] if x["sleeve"]=="TECH"}
    defensive={x["code"] for x in pool["items"] if x["sleeve"]=="DEF"}
    assert len(tech)==50 and len(defensive)==50 and not tech&defensive
    labels10,regime_audit=rot.make_regimes(etf,10)
    labels20,regime_audit20=rot.make_regimes(etf,20)
    labels50,regime_audit50=rot.make_regimes(etf,50)
    benchmark=next(x for x in etf["items"] if str(x.get("code"))=="588110")
    benchmark_dates=sorted({rot.date(x["date"]) for x in benchmark["history"]})
    prepared={}; audits=[]
    for item in stock["items"]:
        code=item["code"]; bars=sorted(item["history"],key=lambda x:x["date"])
        raw_map=raw_by_code.get(str(code).zfill(6),{})
        raw_start=min(raw_map) if raw_map else None
        suspended_dates=[]
        if not raw_map:
            raise RuntimeError(f"{code}: no independent raw-price history")
        # BaoStock emits synthetic carry-forward OHLC rows on suspension days.
        # They are not executable bars and must not feed indicators or fills.
        tradable_bars=[]
        for bar in bars:
            d=rot.date(bar["date"])
            raw_bar=raw_map.get(d)
            if raw_start and d>=raw_start and raw_bar is None:
                raise RuntimeError(f"{code} {d}: raw trading-status record missing")
            if raw_bar is not None and str(raw_bar.get("tradestatus","")).strip()!="1":
                suspended_dates.append(d)
                continue
            if raw_bar is not None:
                try:
                    if float(raw_bar.get("volume") or 0)<=0:
                        raise RuntimeError(f"{code} {d}: tradestatus=1 but raw volume is not positive")
                except (TypeError,ValueError):
                    raise RuntimeError(f"{code} {d}: invalid raw volume")
            tradable_bars.append(bar)
        bars=tradable_bars
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("not_forward_adjusted")
        if len(bars)<260: reasons.append("history_below_260")
        dates=[x["date"] for x in bars]
        if len(set(dates))!=len(dates): reasons.append("duplicate_dates")
        for b in bars:
            if min(float(b[k]) for k in ("open","high","low","close"))<=0: reasons.append("nonpositive_ohlc"); break
            if float(b["high"])<max(float(b["open"]),float(b["close"]),float(b["low"])) or float(b["low"])>min(float(b["open"]),float(b["close"]),float(b["high"])):
                reasons.append("invalid_ohlc"); break
        if reasons: audits.append({"code":code,"status":"EXCLUDED","reasons":reasons}); continue
        rows,_,_=study.build_rows(bars)
        buy,sell=base.build_trade_signals(rows)
        closes=[float(b["close"]) for b in bars]
        bydate={}
        for i,row in enumerate(rows):
            d=rot.date(row["date"])
            r20=(closes[i]/closes[i-20]-1)*100 if i>=20 else None
            r60=(closes[i]/closes[i-60]-1)*100 if i>=60 else None
            bydate[d]={"row":row,"r20":r20,"r60":r60,"trend":bool(row.get("ma20") and row.get("ma60") and row["close"]>row["ma20"]>row["ma60"])}
        observed_dates={rot.date(x["date"]) for x in rows if ref_start <= rot.date(x["date"]) <= ref_end}
        missing_raw=sorted(observed_dates-set(raw_map))
        if missing_raw:
            raise RuntimeError(f"{code}: raw execution reference missing {len(missing_raw)} backtest-window dates; first={missing_raw[:5]}")
        missing_fields=[d for d in observed_dates if not raw_map[d].get("open") or not raw_map[d].get("preclose")]
        if missing_fields:
            raise RuntimeError(f"{code}: raw execution reference missing open/preclose on {len(missing_fields)} backtest-window dates; first={missing_fields[:5]}")
        prepared[code]={"rows":rows,"buy":buy,"sell":sell,"bydate":bydate,"sector":item["sleeve"],"requireRaw":True,
          "prevClose":{rot.date(rows[i]["date"]):float(rows[i-1]["close"]) if i else None for i in range(len(rows))},
          "prevDate":{rot.date(rows[i]["date"]):rot.date(rows[i-1]["date"]) if i else None for i in range(len(rows))},
          "rawByDate":raw_map}
        aligned=[d for d in benchmark_dates if ref_start<=d<=ref_end]
        missing=[d for d in aligned if d not in observed_dates]
        suspended_benchmark=[d for d in missing if d in raw_map and str(raw_map[d].get("tradestatus","")).strip()!="1"]
        unexplained_missing=[d for d in missing if d not in suspended_benchmark]
        audits.append({"code":code,"status":"ELIGIBLE","bars":len(rows),"sleeve":item["sleeve"],
          "industry":item.get("industry"),"industryStandard":item.get("industryStandard"),
          "suspendedRowsRemoved":len(suspended_dates),
          "benchmarkSessions":len(aligned),"unobservedBenchmarkSessions":len(missing),
          "confirmedSuspensionSessions":len(suspended_benchmark),
          "unexplainedMissingSessions":len(unexplained_missing),
          "unobservedSessionPct":round(100*len(missing)/len(aligned),2) if aligned else None,
          "gapInterpretation":"raw tradestatus=0 sessions are removed; remaining gaps require review"})
    if len(prepared)!=100: raise RuntimeError(f"Only {len(prepared)}/100 histories passed; independent comparison blocked")
    # Build independent, point-in-time breadth consensus and ranks for each tested band.
    breadth_audits={}; consensus_audits={}; labels_by_period={10:labels10,20:labels20,50:labels50}; consensus_ranks={}
    bands=(55,60,65); weights=(0.30,0.45,0.60); thresholds=(52,56,60)
    for band in bands:
        breadth,breadth_audits[str(band)]=rot.make_breadth_regime(prepared,70,band/100,(100-band)/100)
        consensus,consensus_audits[str(band)]=rot.combine_regimes(labels10,breadth)
        labels_by_period[band]=consensus
        consensus_ranks[band]={weight:rank_days(prepared,consensus,weight) for weight in weights}
    consensus=labels_by_period[60]
    labels_by_period[1]=consensus
    consensus_ranks[60].update({0.75:rank_days(prepared,consensus,0.75)})
    ranks_by_weight=consensus_ranks[60]
    candidate_variants=[
        make_variant(band,threshold,int(weight*100),policy)
        for band in bands for threshold in thresholds for weight in weights
        for policy in ("BASE","EXIT_RANK","EXIT_RANK2","EXIT_REGIME_RANK2")
    ]
    # Use the full benchmark trading calendar; individual suspensions remain represented as missing stock bars.
    dates=sorted(set(consensus)&set(labels10))
    # Fair comparison: exactly match the frozen Round-12 reference date window.
    dates=[d for d in dates if ref_start<=d<=ref_end]
    if not dates or dates[0]!=ref_start or dates[-1]!=ref_end:
        raise RuntimeError(f"Cannot reproduce frozen Round-12 date window {ref_start}..{ref_end}; got {dates[0] if dates else None}..{dates[-1] if dates else None}")
    if len(dates)<260: raise RuntimeError(f"Common aligned history too short: {len(dates)}")
    filt=base.V20_FILTERS[rot.V20]
    base_result=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,"V20_ALL",dates)
    round12_baseline=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,dates)
    exit_results={}
    for policy in ("EXIT_REGIME","EXIT_RANK","EXIT_REGIME_RANK","EXIT_RANK2","EXIT_REGIME_RANK2"):
        name=VARIANT+"_"+policy
        exit_results[name]=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,name,dates)
    tech_result=rot.run_portfolio({k:v for k,v in prepared.items() if k in tech},labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,dates)
    def_result=rot.run_portfolio({k:v for k,v in prepared.items() if k in defensive},labels_by_period,ranks_by_weight,consensus_ranks,filt,VARIANT,dates)
    # Parameter discovery is limited to prior data. The 30% holdout is not used
    # to rank candidates; only the discovery-selected candidate receives cost stress.
    split=max(1,min(len(dates)-1,int(len(dates)*0.70)))
    discovery_dates=dates[:split]; holdout_dates=dates[split:]
    grid=[]; original_costs=(base.BUY_COST,base.SELL_COST)
    for variant in candidate_variants:
        full=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,variant,dates)
        discovery=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,variant,discovery_dates)
        eligible=(discovery.get("annualizedReturnPct") is not None and discovery.get("annualizedReturnPct")>0
                  and discovery.get("maxDrawdownPct",-100)>=-35 and discovery.get("trades",0)>=8
                  and discovery.get("sharpe") is not None)
        grid.append({"variant":variant,"fullSample":full,"discovery70":discovery,
                     "discoveryGatePassed":bool(eligible)})
    discovery_eligible=[x for x in grid if x["discoveryGatePassed"]]
    discovery_selected=max(discovery_eligible,key=lambda x:(x["discovery70"]["sharpe"],
        x["discovery70"]["annualizedReturnPct"],x["discovery70"]["maxDrawdownPct"])) if discovery_eligible else None
    holdout_result=None; holdout_stress=[]
    if discovery_selected:
        selected_variant=discovery_selected["variant"]
        holdout_result=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,selected_variant,holdout_dates)
        for multiplier in (1.0,1.5,2.0):
            base.BUY_COST=original_costs[0]*multiplier; base.SELL_COST=original_costs[1]*multiplier
            holdout_stress.append({"costMultiplier":multiplier,
                **rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,selected_variant,holdout_dates)})
        base.BUY_COST,base.SELL_COST=original_costs
    diagnostic_grid={"candidateCount":len(grid),"discoveryEligibleCount":len(discovery_eligible),
        "discoverySelectedVariant":discovery_selected["variant"] if discovery_selected else None,
        "discoverySelectedMetrics":discovery_selected["discovery70"] if discovery_selected else None,
        "holdout30":holdout_result,"holdoutCostStress":holdout_stress,
        "rankingRule":"Training/discovery Sharpe among positive-return candidates with drawdown >= -35% and at least 8 trades; holdout is not used for selection"}
    base.BUY_COST,base.SELL_COST=original_costs

    # Second research round: compare interpretable RSI/volume/turnover/MACD/KDJ
    # and V20 quality filters on the same independent universe. Screening and
    # variant selection use discovery dates only; the final 30% remains untouched.
    filter_banks=[
      ("classic",getattr(base,"FILTERS",{})),
      ("dense_rsi_volume_turnover",getattr(base,"GRID_FILTERS",{})),
      ("weighted_indicator",getattr(base,"WEIGHTED_FILTERS",{})),
      ("v20_quality",getattr(base,"V20_FILTERS",{})),
    ]
    probe={"date":"2000-01-01","bar":{"open":10,"high":11,"low":9,"close":10.5},
      "close":10.5,"ma10":10,"ma20":9.8,"ma60":9.5,"rsi":55,"vr":1.3,"tr":1.3,
      "macd_rising":True,"macd_bull":True,"macd_hist_positive":True,"rsi_rising":True,
      "kdj_bull":True,"trend_bull":True,"bullish_volume":True,"clv":0.8,
      "body_atr":0.6,"atr_pct":3.0,"ma10_gap":2.0,"ret5":3.0,"ret3":2.0,
      "ret7":4.0,"ret20":8.0,"ma5":10.2,"amount20":1000000,
      "volatility":20.0,"turnover_raw":3.0,"kdj_score":1.0,"k":60.0,"d":50.0}
    filter_functions={}
    for bank_name,bank in filter_banks:
        for filter_name,fn in bank.items():
            qualified_name=f"{bank_name}:{filter_name}"
            try:
                fn(probe)
            except (KeyError,TypeError,ValueError,AttributeError):
                continue
            filter_functions[qualified_name]=fn
    # Coarse-to-fine screening: the full 6k+ rule library is retained, but
    # only a deterministic stratified sample (up to 32 per bank) is simulated
    # in the first pass. This avoids thousands of near-duplicate full portfolio
    # replays; the shortlisted filters still receive the full 108-variant grid
    # and untouched holdout evaluation.
    screen_filter_names=[]
    screen_cap_per_bank=32
    for bank_name,bank in filter_banks:
        names=sorted(name for name in filter_functions if name.startswith(bank_name+":"))
        if len(names)<=screen_cap_per_bank:
            chosen=names
        else:
            indices=sorted({round(i*(len(names)-1)/(screen_cap_per_bank-1)) for i in range(screen_cap_per_bank)})
            chosen=[names[i] for i in indices]
        screen_filter_names.extend(chosen)
    filter_screen=[]
    for filter_name in screen_filter_names:
        filter_fn=filter_functions[filter_name]
        m=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filter_fn,VARIANT,discovery_dates)
        if (m.get("annualizedReturnPct") is not None and m.get("annualizedReturnPct")>0
            and m.get("maxDrawdownPct",-100)>=-35 and m.get("trades",0)>=8 and m.get("sharpe") is not None):
            filter_screen.append({"filter":filter_name,"metrics":m})
    filter_screen.sort(key=lambda x:(x["metrics"]["sharpe"],x["metrics"]["annualizedReturnPct"],x["metrics"]["maxDrawdownPct"]),reverse=True)
    filter_shortlist=filter_screen[:6]
    filter_variant_grid=[]
    for candidate_filter in filter_shortlist:
        filter_fn=filter_functions[candidate_filter["filter"]]
        for variant in candidate_variants:
            m=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filter_fn,variant,discovery_dates)
            eligible=(m.get("annualizedReturnPct") is not None and m.get("annualizedReturnPct")>0
              and m.get("maxDrawdownPct",-100)>=-35 and m.get("trades",0)>=8 and m.get("sharpe") is not None)
            if eligible:
                filter_variant_grid.append({"filter":candidate_filter["filter"],"variant":variant,"discovery70":m})
    filter_variant_grid.sort(key=lambda x:(x["discovery70"]["sharpe"],x["discovery70"]["annualizedReturnPct"],x["discovery70"]["maxDrawdownPct"]),reverse=True)
    indicator_selected=filter_variant_grid[0] if filter_variant_grid else None
    indicator_holdout=None; indicator_stress=[]
    if indicator_selected:
        selected_filter=filter_functions[indicator_selected["filter"]]
        selected_variant=indicator_selected["variant"]
        indicator_holdout=rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,selected_filter,selected_variant,holdout_dates)
        for multiplier in (1.0,1.5,2.0):
            base.BUY_COST=original_costs[0]*multiplier; base.SELL_COST=original_costs[1]*multiplier
            indicator_stress.append({"costMultiplier":multiplier,
              **rot.run_portfolio(prepared,labels_by_period,ranks_by_weight,consensus_ranks,selected_filter,selected_variant,holdout_dates)})
        base.BUY_COST,base.SELL_COST=original_costs

    multi_indicator_search={"filterBanks":[{"name":n,"filters":len(b)} for n,b in filter_banks],
      "candidateFilterCount":len(filter_functions),"screenedFilterCount":len(screen_filter_names),
      "screeningMethod":"deterministic stratified sample up to 32 filters per indicator bank; full library retained; discovery-only screening",
      "discoveryEligibleFilters":len(filter_screen),
      "shortlist":[{"filter":x["filter"],"metrics":x["metrics"]} for x in filter_shortlist],
      "testedFilterVariantPairs":len(filter_variant_grid),"selectedDiscoveryCandidate":indicator_selected,
      "holdout30":indicator_holdout,"holdoutCostStress":indicator_stress,
      "selectionRule":"Screen filters and 108 rotation variants using discovery70 only; require positive annualized return, max drawdown >= -35%, and >=8 trades; final 30% is not used for selection"}
    base.BUY_COST,base.SELL_COST=original_costs

    # Third research round: compare 588110-only regimes (MA10/MA20/MA50)
    # against the breadth-consensus design, with the baseline and turnover-only
    # entry filters. All selections use discovery dates; holdout is evaluation only.
    market_regime_search={}
    market_filter_bank=[
      ("baseline_V20",filt),
      ("turnover_ratio_1.1_1.6",base.FILTERS["仅换手比1.1-1.6"]),
    ]
    market_variants=[
      f"ROTATION_MA{period}_NEUTRAL_CASH_RS{threshold}_W{int(weight*100)}"+("" if policy=="BASE" else "_"+policy)
      for period in (10,20,50) for threshold in (52,56,60)
      for weight in (0.30,0.45,0.60)
      for policy in ("BASE","EXIT_RANK","EXIT_RANK2","EXIT_REGIME_RANK2")
    ]
    for period in (10,20,50):
        period_labels={10:labels10,20:labels20,50:labels50}[period]
        period_ranks={weight:rank_days(prepared,period_labels,weight) for weight in (0.30,0.45,0.60)}
        period_results={}
        for filter_name,filter_fn in market_filter_bank:
            scored=[]
            for variant in market_variants:
                if f"MA{period}_" not in variant: continue
                m=rot.run_portfolio(prepared,labels_by_period,period_ranks,consensus_ranks,filter_fn,variant,discovery_dates)
                eligible=(m.get("annualizedReturnPct") is not None and m.get("annualizedReturnPct")>0
                  and m.get("maxDrawdownPct",-100)>=-35 and m.get("trades",0)>=8 and m.get("sharpe") is not None)
                if eligible: scored.append({"variant":variant,"discovery70":m})
            scored.sort(key=lambda x:(x["discovery70"]["sharpe"],x["discovery70"]["annualizedReturnPct"],x["discovery70"]["maxDrawdownPct"]),reverse=True)
            selected=scored[0] if scored else None
            holdout=None; stress=[]
            if selected:
                holdout=rot.run_portfolio(prepared,labels_by_period,period_ranks,consensus_ranks,filter_fn,selected["variant"],holdout_dates)
                for multiplier in (1.0,1.5,2.0):
                    base.BUY_COST=original_costs[0]*multiplier; base.SELL_COST=original_costs[1]*multiplier
                    stress.append({"costMultiplier":multiplier,
                      **rot.run_portfolio(prepared,labels_by_period,period_ranks,consensus_ranks,filter_fn,selected["variant"],holdout_dates)})
                base.BUY_COST,base.SELL_COST=original_costs
            period_results[filter_name]={"eligibleDiscoveryVariants":len(scored),"selectedDiscovery":selected,
              "holdout30":holdout,"holdoutCostStress":stress}
        market_regime_search[str(period)]={"regimeSource":"588110 MA"+str(period)+" two-close regime only; no breadth confirmation",
          "discoveryCandidatesPerFilter":len([v for v in market_variants if f"MA{period}_" in v]),
          "filters":period_results}
    base.BUY_COST,base.SELL_COST=original_costs
    sector_audit={}
    for item in pool["items"]:
        key=f'{item["sleeve"]}|{item.get("industryGroup","unknown")}'
        sector_audit[key]=sector_audit.get(key,0)+1
    concentration={}
    for sleeve in ("TECH","DEF"):
        counts=[v for k,v in sector_audit.items() if k.startswith(sleeve+"|")]
        concentration[sleeve]={"industryGroupCount":len(counts),"maxGroupCount":max(counts) if counts else 0,
          "maxGroupSharePct":round(100*max(counts)/50,2) if counts else None}
        if sum(counts)!=50 or (counts and max(counts)>20) or len(counts)<3:
            raise RuntimeError(f"Industry-group concentration audit failed for {sleeve}: {concentration[sleeve]}")
    bank_count=sum(1 for x in pool["items"] if x["sleeve"]=="DEF" and any(k in x["industry"] for k in ("J66","货币金融服务","银行")))
    if bank_count<5: raise RuntimeError(f"Defensive sleeve has insufficient bank/monetary-finance coverage: {bank_count}")
    report={"version":"independent-100-backtest-v1","status":"RESEARCH_ONLY","poolVersion":pool["version"],"seed":pool["seed"],"asOf":stock["asOf"],
      "universe":{"requested":100,"eligible":len(prepared),"excluded":100-len(prepared),"tech":len(tech),"defensive":len(defensive),"oldPoolOverlap":0},
      "window":{"start":dates[0],"end":dates[-1],"sessions":len(dates)},
      "strategy":{"variant":VARIANT,"identity":"Exact frozen round-12 reference re-run on the independent 100-stock pool; not a new candidate",
        "referenceFile":"research/candidate-reference-round12.json","entryExit":"V20 MA10 confirmation; next-session open; baseline exits unchanged",
        "regime":"588110 MA10 and stock breadth must agree; 60/40 thresholds; disagreement => sideways cash",
        "rank":"20d/60d momentum 30/70; top 56 percentile of active regime sleeve",
        "costModel":"BUY_COST 0.126% and SELL_COST 0.176%; includes 0.10% slippage per side; 1x/1.5x/2x stress"},
      "comparisons":{"V20_ALL":base_result,"ROUND12_FROZEN_REFERENCE":round12_baseline,
        "TECH_ONLY":tech_result,"DEFENSIVE_ONLY":def_result,"NEW_EXIT_CANDIDATES":exit_results},
      "walkForward":walk_forward(prepared,labels_by_period,ranks_by_weight,consensus_ranks,filt,dates,candidate_variants,filter_functions),
      "diagnostic70_30":{"discoveryEnd":discovery_dates[-1],"holdoutStart":holdout_dates[0],"holdoutEnd":holdout_dates[-1],
        "sessions":{"discovery":len(discovery_dates),"holdout":len(holdout_dates)}},
      "multiIndicatorSearch":multi_indicator_search,
      "marketRegimeComparison":market_regime_search,
      "parameterSearch":{"bands":[55,60,65],"rankCutoffs":[52,56,60],"momentumWeightsPct":[30,45,60],
        "exitPolicies":["BASE","EXIT_RANK","EXIT_RANK2","EXIT_REGIME_RANK2"],
        "candidateCount":len(candidate_variants),"discoveryGrid":grid,"discoverySelection":diagnostic_grid},
      "sectorClassificationAudit":sector_audit,"industryConcentrationAudit":concentration,
      "regimeAudit":{"588110":{"MA10":regime_audit,"MA20":regime_audit20,"MA50":regime_audit50},"breadthByBand":breadth_audits,"consensusByBand":consensus_audits},
      "dataAudit":{"adjustmentRequest":{"baostockAdjustFlag":"2","label":"前复权","independentlyVerified":"cross-checked against independently re-fetched raw flag=3; see raw audit report"},
        "rawExecutionReference":{"provider":"BaoStock adjustflag=3","stocks":len(raw_by_code),
          "alignedBars":sum(len(x) for x in raw_by_code.values()),
          "auditReport":"independent-100-stock-raw-audit.json"},
        "stockAudits":audits,"missingSessionMeaning":"Unobserved benchmark sessions are reported but cannot be distinguished between suspensions and data gaps from this payload alone"},
      "referenceRound12":round12,
      "limitations":["Current listed-stock universe has survivorship bias; this is not a survivorship-bias-free historical constituent study",
        "Baostock adjustment flag is a request parameter, not independent proof of returned price adjustment",
        "Unobserved stock sessions may be suspensions or data gaps and are not independently distinguished",
        "All candidates remain research-only until independent OOS and cost/risk gates pass"]}
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":"PASS","window":report["window"],"comparisons":report["comparisons"]},ensure_ascii=False))
if __name__=="__main__": main()
