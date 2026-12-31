#!/usr/bin/env python3
"""Keep stock-pool-data.json aligned to the authoritative 88-stock pool.

This is a structural cleanup only: retained historical quotes are explicitly stale
until the full refresh workflow certifies fresh IPO-to-current data.
"""
import json
from pathlib import Path

pool = json.loads(Path("stock-pool.json").read_text(encoding="utf-8"))
data_path = Path("stock-pool-data.json")
data = json.loads(data_path.read_text(encoding="utf-8"))
allowed = {str(x["code"]) for x in pool["items"]}
assert len(allowed) == 88 and pool.get("count") == 88, "Authoritative pool must contain exactly 88 unique stocks"

before_items = data.get("items", [])
kept = [x for x in before_items if str(x.get("code")) in allowed]
by_code = {str(x.get("code")): x for x in kept}
missing = sorted(allowed - set(by_code))
# Preserve one record per authoritative stock. Missing records remain explicit
# unavailable entries; never synthesize prices or historical bars.
data["items"] = [by_code[c] for c in sorted(by_code)]
old_unavailable = data.get("unavailable", [])
data["unavailable"] = [x for x in old_unavailable if str(x.get("code")) in allowed]
for code in missing:
    stock = next(x for x in pool["items"] if str(x["code"]) == code)
    data["unavailable"].append({**stock, "error": "清理旧91只数据后缺少该股票历史记录，等待全量刷新"})
data["poolCount"] = 88
data["valid"] = len(data["items"])
data["fresh"] = 0
data["cached"] = len(data["items"])
data["ok"] = False
data["stale"] = True
data["historyCertified"] = 0
data["legacy91Cleanup"] = {
    "completed": True,
    "removedCodes": sorted({str(x.get("code")) for x in before_items + old_unavailable} - allowed),
    "authoritativePoolCount": 88,
    "retainedRecords": len(data["items"]),
    "missingRecords": missing,
    "note": "仅清理股票池成员；行情记录为旧快照，未通过新鲜度及全历史认证"
}
data["generatedAt"] = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
data_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
assert all(str(x.get("code")) in allowed for x in data["items"])
assert len({str(x.get("code")) for x in data["items"]}) == len(data["items"])
print(json.dumps({"poolCount": 88, "items": len(data["items"]), "missing": missing,
                  "unavailable": len(data["unavailable"]), "fresh": 0, "stale": True,
                  "removed": data["legacy91Cleanup"]["removedCodes"]}, ensure_ascii=False))
