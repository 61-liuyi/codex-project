from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .config_store import LOG_DIR, read_json, write_json
from .logger import mask_secret


PROBE_KEYWORDS = ["qianchuan", "jinritemai", "ad", "advertiser", "account", "user", "shop", "company", "profile", "plan", "product", "material", "creative", "video"]
FIELD_ALIASES = {
    "account_name": ["account_name", "accountName", "advertiser_name", "advertiserName", "name", "company_name", "companyName"],
    "advertiser_id": ["advertiser_id", "advertiserId", "account_id", "accountId", "adv_id", "advId"],
    "aavid": ["aavid", "aa_id", "aaId"],
    "shop_name": ["shop_name", "shopName", "shop", "shop_name_text", "company_name", "companyName"],
    "shop_id": ["shop_id", "shopId"],
    "user_id": ["user_id", "userId"],
    "total_cost": ["total_cost", "totalCost", "stat_cost", "statCost", "cost", "consume", "total_consume", "totalConsume"],
    "net_roi": ["net_roi", "netRoi", "pay_order_roi", "payOrderRoi", "roi"],
    "net_gmv": ["net_gmv", "netGmv", "pay_order_gmv", "payOrderGmv", "成交金额", "gmv"],
    "net_orders": ["net_orders", "netOrders", "pay_order_count", "payOrderCount", "order_count", "orderCount"],
    "account_balance": ["account_balance", "accountBalance", "balance", "cash_balance", "cashBalance"],
}


def probe_dir_for(account_uuid: str) -> Path:
    path = LOG_DIR / "qianchuan_api_probe" / account_uuid
    path.mkdir(parents=True, exist_ok=True)
    return path


def should_capture_url(url: str, rules: dict | None = None) -> bool:
    text = (url or "").lower()
    keywords = list(PROBE_KEYWORDS)
    for rule in (rules or {}).values():
        if isinstance(rule, dict):
            keywords.extend([str(x).lower() for x in rule.get("url_keywords") or []])
    return any(k and k in text for k in keywords)


def redact_json(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if any(secret in str(key).lower() for secret in ("token", "secret", "cookie", "auth", "password")):
                result[key] = mask_secret(item)
            else:
                result[key] = redact_json(item)
        return result
    if isinstance(value, list):
        return [redact_json(x) for x in value[:80]]
    return value


def save_probe_payload(account_uuid: str, url: str, payload: Any) -> str:
    root = probe_dir_for(account_uuid)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_id = uuid4().hex[:8]
    path = root / f"{timestamp}_{safe_id}.json"
    path.write_text(json.dumps({"url": url, "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "payload": redact_json(payload)}, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def iter_json_items(value: Any, path: str = ""):
    if isinstance(value, dict):
        for key, item in value.items():
            next_path = f"{path}.{key}" if path else str(key)
            yield next_path, key, item
            yield from iter_json_items(item, next_path)
    elif isinstance(value, list):
        for idx, item in enumerate(value[:200]):
            next_path = f"{path}[{idx}]"
            yield next_path, str(idx), item
            yield from iter_json_items(item, next_path)


def find_account_candidates(payload: Any) -> dict:
    found = {key: "" for key in FIELD_ALIASES}
    paths = {key: "" for key in FIELD_ALIASES}
    for path, key, value in iter_json_items(payload):
        for field, aliases in FIELD_ALIASES.items():
            if found[field]:
                continue
            if key in aliases and value not in (None, "", []):
                text = str(value)
                if field.endswith("_id") or field in {"advertiser_id", "aavid"}:
                    match = re.search(r"\d{5,}", text)
                    found[field] = match.group(0) if match else text
                else:
                    found[field] = text[:120]
                paths[field] = path
    return {"fields": found, "paths": paths}


def analyze_probe_files(account_uuid: str) -> dict:
    root = probe_dir_for(account_uuid)
    candidates = []
    best = {"fields": {}, "paths": {}, "source_file": ""}
    best_score = 0
    for path in sorted(root.glob("*.json"))[-80:]:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        result = find_account_candidates(doc.get("payload"))
        score = int(bool(result["fields"].get("account_name"))) + int(bool(result["fields"].get("advertiser_id"))) + int(bool(result["fields"].get("aavid"))) + int(bool(result["fields"].get("shop_name")))
        item = {"file": str(path), "url": doc.get("url", ""), "score": score, **result}
        candidates.append(item)
        if score > best_score:
            best = item
            best_score = score
    return {"probe_dir": str(root), "best": best, "candidates": candidates}


def get_probe_result(account_uuid: str) -> dict:
    return analyze_probe_files(account_uuid)


def get_api_rules() -> dict:
    return read_json("qianchuan_api_rules.json", {})


def save_api_rules(rules: dict) -> dict:
    write_json("qianchuan_api_rules.json", rules or {})
    return get_api_rules()
