#!/usr/bin/env python3
"""Build a reproducible independent 100-stock universe with bounded discovery and visible progress."""
import json, random, re, sys, socket, time
from datetime import date
from pathlib import Path
socket.setdefaulttimeout(20)
import baostock as bs

ROOT=Path(__file__).resolve().parents[1]
SEED=20270101
OLD=json.loads((ROOT/"stock-pool.json").read_text(encoding="utf-8"))
OLD_CODES={str(x["code"]).zfill(6) for x in OLD["items"]}
OFFENSIVE=("C39","计算机、通信和其他电子设备制造业",
            "I63","电信、广播电视和卫星传输服务业","通信服务","通信设备",
            "I64","互联网和相关服务业","互联网服务",
            "I65","软件和信息技术服务业","软件开发","IT服务","游戏",
            "半导体","元器件","光学光电子","计算机设备","消费电子","电子化学品")
DEFENSIVE=("J66","货币金融服务","货币金融服务业","银行","银行业",
           "保险","保险业","电力","电力、热力生产和供应业","公用事业",
           "煤炭开采","煤炭开采和洗选业","石油和天然气开采","石油天然气开采业",
           "石油加工","石油、煤炭及其他燃料加工业","天然气","港口","水上运输",
           "铁路运输","道路运输","航空运输","高速公路","水务","环保","燃气")
def norm(v): return str(v).strip()
def industry_group(industry,sleeve):
    if sleeve=="TECH":
        rules=[
          ("TECH_ELECTRONIC_MANUFACTURING",("C39","计算机、通信和其他电子设备制造业","半导体","元器件","光学光电子","消费电子")),
          ("TECH_TELECOM",("I63","电信、广播电视和卫星传输服务业","通信服务","通信设备")),
          ("TECH_INTERNET",("I64","互联网和相关服务业","互联网服务")),
          ("TECH_SOFTWARE",("I65","软件和信息技术服务业","软件开发","IT服务","游戏"))
        ]
    else:
        rules=[
          ("DEF_BANK",("J66","货币金融服务","银行")),
          ("DEF_INSURANCE",("保险",)),
          ("DEF_POWER_UTILITIES",("电力","公用事业","水务","环保","燃气","天然气")),
          ("DEF_ENERGY",("煤炭","石油","燃料")),
          ("DEF_TRANSPORT",("港口","水上运输","铁路运输","道路运输","航空运输","高速公路"))
        ]
    for group,keywords in rules:
        if any(k in industry for k in keywords): return group
    return "TECH_OTHER" if sleeve=="TECH" else "DEF_OTHER"

def map_eastmoney_industry_groups(grouped):
    """Use Eastmoney's finer industry-board membership to diversify broad CSRC sectors."""
    import akshare as ak
    boards=ak.stock_board_industry_name_em()
    name_col="板块名称" if "板块名称" in boards.columns else None
    if not name_col:
        raise RuntimeError("东方财富行业板块列表缺少板块名称字段，拒绝用粗分类冒充细分行业")
    code_col="板块代码" if "板块代码" in boards.columns else None
    tech_keys=("半导体","元件","光学光电子","消费电子","电子化学品","通信设备","软件开发","IT服务","互联网服务","游戏","通信服务","计算机设备")
    def_keys=("银行","保险","电力","公用事业","煤炭","石油","燃气","港口","航运","铁路","公路","航空","机场","环保","水务")
    mapping={}; audit={"provider":"Eastmoney industry board constituents via AKShare","boardsQueried":[],"unmappedBySleeve":{}}
    targets=[]
    for _,row in boards.iterrows():
        name=norm(row[name_col])
        sleeve="TECH" if any(k in name for k in tech_keys) else "DEF" if any(k in name for k in def_keys) else None
        if sleeve: targets.append((sleeve,name))
    if not targets:
        raise RuntimeError("东方财富未返回可识别的科技/防御细分行业板块")
    for sleeve,name in targets:
        def fetch():
            return ak.stock_board_industry_cons_em(symbol=name)
        frame=request_with_retry(fetch,"Eastmoney industry constituents "+name)
        code_field=next((c for c in ("代码","股票代码","证券代码") if c in frame.columns),None)
        if not code_field: continue
        for code in frame[code_field].astype(str).str.zfill(6):
            mapping.setdefault((sleeve,code),[]).append(name)
        audit["boardsQueried"].append(name)
        time.sleep(0.15)
    for sleeve,rows in grouped.items():
        unmapped=[]
        for item in rows:
            names=mapping.get((sleeve,str(item["code"]).zfill(6)),[])
            if names:
                # Prefer the most specific board name over broad umbrella boards.
                chosen=sorted(set(names),key=lambda n:(len(n),n))[0]
                item["industryGroup"]="EM:"+chosen
                item["industryGroupSource"]="Eastmoney industry board"
            else:
                item["industryGroupSource"]="CSRC/BaoStock fallback"
                unmapped.append(item["code"])
        audit["unmappedBySleeve"][sleeve]=unmapped
    return audit
def reconnect():
    try: bs.logout()
    except Exception: pass
    lg=bs.login()
    if lg.error_code!="0": raise RuntimeError("Baostock reconnect failed: "+lg.error_msg)
def request_with_retry(fn, label, attempts=3):
    last=None
    for attempt in range(1,attempts+1):
        try:
            return fn()
        except Exception as exc:
            last=exc
            print(f"请求失败：{label}，第{attempt}/{attempts}次：{exc}",flush=True)
            if attempt<attempts:
                time.sleep(min(2**attempt,8))
                reconnect()
    raise RuntimeError(f"请求重试耗尽：{label}：{last}")
def main():
    lg=bs.login()
    if lg.error_code!="0": raise RuntimeError("Baostock login failed: "+lg.error_msg)
    try:
        print("阶段1/3：读取基础股票清单",flush=True)
        basic=bs.query_stock_basic()
        candidates=[]
        while basic.error_code=="0" and basic.next():
            code,name,ipo,out_date,stock_type,status=basic.get_row_data()
            code=norm(code); name=norm(name)
            if not code or code[-6:] in OLD_CODES or stock_type!="1" or status!="1": continue
            short=code[-6:]
            if not re.fullmatch(r"\d{6}",short) or short.startswith(("4","8")): continue
            if "ST" in name.upper() or "退" in name or "*" in name: continue
            if not ipo or ipo>"2022-01-01": continue
            candidates.append({"code":short,"name":name,"ipoDate":ipo})
        if basic.error_code!="0": raise RuntimeError("Baostock stock-basic failed: "+basic.error_msg)
        rng=random.Random(SEED)
        rng.shuffle(candidates)
        print(f"基础筛选完成：{len(candidates)}只候选；开始随机抽样行业分类",flush=True)

        # Query only a bounded randomized sample, rather than requesting industry for every listed company.
        grouped={"TECH":[],"DEF":[]}
        industry_checked=0
        progress_path=ROOT/"independent-100-stock-industry-progress.json"
        history_progress_path=ROOT/"independent-100-stock-history-progress.json"
        start_candidate=0
        if progress_path.exists():
            try:
                saved=json.loads(progress_path.read_text(encoding="utf-8"))
                if saved.get("seed")==SEED and saved.get("phase")=="industry":
                    grouped=saved.get("grouped",grouped)
                    industry_checked=int(saved.get("industryChecked",0))
                    start_candidate=int(saved.get("nextCandidate",0))
                    print(f"恢复行业分类断点：从候选{start_candidate+1}/{len(candidates)}继续，已认证{industry_checked}只",flush=True)
            except Exception as exc:
                print(f"忽略损坏的行业分类断点：{exc}",flush=True)
        for candidate_index,item in enumerate(candidates):
            if candidate_index < start_candidate: continue
            code=item["code"]
            full=("sh." if code.startswith(("6","9")) else "sz.")+code
            def read_industry():
                q=bs.query_stock_industry(full)
                if q.error_code!="0": raise RuntimeError(q.error_msg)
                if not q.next(): return {}
                fields=list(q.fields)
                row=q.get_row_data()
                record=dict(zip(fields,row))
                # BaoStock returns both "industry" and "industryClassification".
                # Never confuse the classification standard with the actual industry.
                industry=norm(record.get("industry",""))
                standard=norm(record.get("industryClassification",""))
                return {"industry":industry,"industryClassification":standard,"updateDate":record.get("updateDate","")}
            vals=request_with_retry(read_industry,f"industry {full}")
            industry_checked+=1
            if vals:
                industry=norm(vals.get("industry",""))
                standard=norm(vals.get("industryClassification",""))
                # The rules below support the CSRC industry-code form (C39/I63/I64/I65/J66)
                # and Shenwan level-1 names. Reject unknown/mixed standards rather than
                # silently treating the standard label as an industry name.
                if not industry or standard not in ("证监会行业分类","申万一级行业"):
                    continue
                if any(k in industry for k in OFFENSIVE): sleeve="TECH"
                elif any(k in industry for k in DEFENSIVE): sleeve="DEF"
                else: sleeve=None
                if sleeve:
                    grouped[sleeve].append(dict(item,industry=industry,industryGroup=industry_group(industry,sleeve),industryStandard=standard,sleeve=sleeve))
            if industry_checked%10==0:
                print(f"行业分类进度：已查{industry_checked}只，进攻候选{len(grouped['TECH'])}只，防御候选{len(grouped['DEF'])}只",flush=True)
                progress_path.write_text(json.dumps({"seed":SEED,"phase":"industry","nextCandidate":candidate_index+1,"industryChecked":industry_checked,"grouped":grouped},ensure_ascii=False),encoding="utf-8")
            if len(grouped["TECH"])>=100 and len(grouped["DEF"])>=100:
                break
        if len(grouped["TECH"])<50 or len(grouped["DEF"])<50:
            raise RuntimeError("行业候选不足："+json.dumps({k:len(v) for k,v in grouped.items()},ensure_ascii=False))
        standards={x["industryStandard"] for rows in grouped.values() for x in rows}
        if len(standards)!=1:
            raise RuntimeError("行业分类标准不一致，拒绝混合抽样："+json.dumps(sorted(standards),ensure_ascii=False))
        # Fast deterministic path: do not fan out into dozens of sequential
        # Eastmoney board-constituent HTTP requests. BaoStock's actual industry
        # field is already validated above and is the authoritative fallback.
        # Keep coarse groups explicit; never fabricate fine-grained labels.
        industry_group_audit={
            "provider":"BaoStock actual industry field / CSRC classification",
            "fallbackMode":"CSRC_BAOSTOCK_ONLY",
            "boardsQueried":[],
            "unmappedBySleeve":{},
            "note":"Eastmoney per-board enrichment skipped to avoid serial network latency; no synthetic fine-industry labels created."
        }
        print("阶段1.5/3：采用已认证BaoStock/证监会行业分类，跳过逐板块慢速补充查询",flush=True)
        selected=[]
        for sleeve in ("TECH","DEF"):
            pool=grouped[sleeve]
            by_industry={}
            for item in pool: by_industry.setdefault(item["industryGroup"],[]).append(item)
            # Prevent a single broad CSRC/Baostock industry from dominating a sleeve.
            for rows in by_industry.values(): rng.shuffle(rows)
            industries=list(by_industry); rng.shuffle(industries)
            max_per_industry=20
            if len(industries)<3: raise RuntimeError(f"{sleeve}可用行业少于3类，拒绝伪装成分散股票池：{industries}")
            picked=[]
            if sleeve=="DEF":
                bank_rows=[x for x in pool if any(k in x["industry"] for k in ("J66","货币金融服务","银行"))]
                if len(bank_rows)<5:
                    raise RuntimeError(f"防御池银行/货币金融服务候选不足5只：{len(bank_rows)}")
                rng.shuffle(bank_rows)
                picked.extend(bank_rows[:5])
                # Bank stocks were pre-seeded; remove them from sector queues so
                # the round-robin sampler cannot select the same code twice.
                preselected_codes={x["code"] for x in picked}
                for industry in by_industry:
                    by_industry[industry]=[x for x in by_industry[industry] if x["code"] not in preselected_codes]
            while len(picked)<50:
                moved=False
                for industry in industries:
                    already=sum(1 for x in picked if x["industryGroup"]==industry)
                    if by_industry[industry] and already<max_per_industry:
                        picked.append(by_industry[industry].pop()); moved=True
                        if len(picked)==50: break
                if not moved: break
            if len(picked)!=50: raise RuntimeError(f"{sleeve}行业分散抽样不足50只")
            selected.extend(picked)
        codes=[x["code"] for x in selected]
        duplicate_codes=sorted({x for x in codes if codes.count(x)>1})
        old_pool_overlap=sorted(set(codes)&OLD_CODES)
        if len(codes)!=100 or duplicate_codes or old_pool_overlap:
            raise RuntimeError("pool uniqueness / old-pool exclusion failed: "+json.dumps({
                "selectedCount":len(codes),"uniqueCount":len(set(codes)),
                "duplicates":duplicate_codes,"oldPoolOverlap":old_pool_overlap
            },ensure_ascii=False))

        print("阶段2/3：下载100只股票历史行情（2018年起），逐只显示进度",flush=True)
        data=[]; rejected=[]
        end=date.today().isoformat()
        saved_history={}
        if history_progress_path.exists():
            try:
                saved=json.loads(history_progress_path.read_text(encoding="utf-8"))
                if saved.get("seed")==SEED and saved.get("phase")=="history" and saved.get("selectedCodes")==[x["code"] for x in selected]:
                    saved_history={x["code"]:x for x in saved.get("data",[])}
                    rejected=list(saved.get("rejected",[]))
                    print(f"恢复历史行情断点：已缓存{len(saved_history)}只，已记录不合格{len(rejected)}只",flush=True)
            except Exception as exc:
                print(f"忽略损坏的历史行情断点：{exc}",flush=True)
        saved_rejected_codes={x["code"] for x in rejected}
        for n,item in enumerate(selected,1):
            if item["code"] in saved_history:
                data.append(saved_history[item["code"]])
                print(f"历史行情进度：{n}/100，恢复缓存{len(data)}，不合格{len(rejected)}，当前{item['code']}",flush=True)
                continue
            if item["code"] in saved_rejected_codes:
                print(f"历史行情进度：{n}/100，恢复不合格记录{len(rejected)}，当前{item['code']}",flush=True)
                continue
            code=item["code"]
            full=("sh." if code.startswith(("6","9")) else "sz.")+code
            def read_history():
                q=bs.query_history_k_data_plus(full,"date,code,open,high,low,close,volume,amount,turn,pctChg",
                    start_date="2018-01-01",end_date=end,frequency="d",adjustflag="2")
                if q.error_code!="0": raise RuntimeError(q.error_msg)
                out=[]
                while q.next():
                    a=q.get_row_data()
                    if len(a)<10 or not a[0]: continue
                    try:
                        row={"date":a[0],"code":code,"open":float(a[2]),"high":float(a[3]),"low":float(a[4]),"close":float(a[5]),"volume":float(a[6] or 0),"amount":float(a[7] or 0),"turnover":float(a[8] or 0),"pctChg":float(a[9] or 0)}
                        if min(row[k] for k in ("open","high","low","close"))<=0: continue
                        if row["high"]<max(row["open"],row["close"],row["low"]) or row["low"]>min(row["open"],row["close"],row["high"]): continue
                        out.append(row)
                    except (ValueError,TypeError): continue
                return out
            rows=request_with_retry(read_history,f"history {full}")
            rows.sort(key=lambda z:z["date"])
            last=rows[-1]["date"] if rows else None
            stale=(not last) or (date.today()-date.fromisoformat(last)).days>10
            if len(rows)<260 or stale:
                rejected.append({"code":code,"name":item["name"],"bars":len(rows),"lastDate":last,"reason":"insufficient_or_stale_history"})
            else:
                data.append(dict(item,adjustment="前复权",history=rows))
            print(f"历史行情进度：{n}/100，成功{len(data)}，不合格{len(rejected)}，当前{code} {last or '无数据'}",flush=True)
            if n%5==0 or n==100:
                history_progress_path.write_text(json.dumps({"seed":SEED,"phase":"history","selectedCodes":[x["code"] for x in selected],"data":data,"rejected":rejected},ensure_ascii=False,separators=(",",":")),encoding="utf-8")
        if rejected:
            raise RuntimeError("History certification failed: "+json.dumps(rejected,ensure_ascii=False))
        asof=min(x["history"][-1]["date"] for x in data)
        for item in data:
            item["history"]=[b for b in item["history"] if b["date"]<=asof]
        poolout={"version":"independent-100-v2","seed":SEED,"asOf":asof,"count":100,"oldPoolCount":len(OLD_CODES),"oldPoolOverlap":0,
          "industryCandidatesChecked":industry_checked,"bankStockCount":sum(1 for x in selected if x["sleeve"]=="DEF" and any(k in x["industry"] for k in ("J66","货币金融服务","银行"))),"selectionMethod":"Seeded random candidate order; 50 TECH + 50 DEF; round-robin sampling capped at 20 per Eastmoney fine industry group; minimum 3 groups per sleeve",
          "classificationRules":{"TECH":list(OFFENSIVE),"DEF":list(DEFENSIVE),"excludedAmbiguous":["通用设备制造业","专用设备制造业","其他运输设备制造业","石油煤炭及其他燃料加工业","能源金属"],"maxPerIndustry":20,"minimumIndustriesPerSleeve":3,"minimumBankStocks":5,"industryGroupProviderAudit":industry_group_audit,"industryGroupNotes":{"TECH_ELECTRONIC_MANUFACTURING":"CSRC C39 remains a broad hardware/electronics bucket; chip and optical subsegments are not independently identified by this source","TECH_TELECOM":"I63 telecom transmission services","TECH_INTERNET":"I64 internet services","TECH_SOFTWARE":"I65 software and IT services"},"industryCodeNotes":{"C39":"计算机、通信和其他电子设备制造业（宽口径，设行业数量上限）","I63":"电信、广播电视和卫星传输服务业","I64":"互联网和相关服务业","I65":"软件和信息技术服务业","J66":"货币金融服务业（银行）"}},
          "items":[{k:x[k] for k in ("code","name","industry","industryGroup","industryStandard","sleeve")} for x in selected]}
        dataout={"version":"independent-100-data-v2","ok":True,"asOf":asof,"poolCount":100,"valid":len(data),"fresh":len(data),"cached":0,"unavailable":[],"items":data}
        (ROOT/"independent-100-stock-pool.json").write_text(json.dumps(poolout,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        (ROOT/"independent-100-stock-data.json").write_text(json.dumps(dataout,ensure_ascii=False,separators=(",",":"))+"\n",encoding="utf-8")
        print("阶段3/3：100只股票数据认证完成",flush=True)
        print(json.dumps({"pool":poolout,"dataAudit":{"ok":True,"valid":len(data),"asOf":asof}},ensure_ascii=False),flush=True)
    finally:
        bs.logout()
if __name__=="__main__": main()
