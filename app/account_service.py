from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .config_store import BROWSER_PROFILE_DIR, read_json, write_json


ACCOUNTS_FILE = "accounts.json"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def metric_float(value) -> float | None:
    text = str(value or "").replace(",", "").replace("元", "").replace("￥", "").replace("¥", "").strip()
    if not text:
        return None
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except Exception:
        return None


def format_ratio(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


class AccountService:
    def list_accounts(self) -> list[dict]:
        data = read_json(ACCOUNTS_FILE, [])
        accounts = data if isinstance(data, list) else []
        normalized = [self.normalize_account(account) for account in accounts]
        if normalized != accounts:
            self.save_accounts(normalized)
        return normalized

    def get_account(self, account_uuid: str) -> dict | None:
        for account in self.list_accounts():
            if account.get("uuid") == account_uuid:
                return account
        return None

    def save_accounts(self, accounts: list[dict]) -> list[dict]:
        write_json(ACCOUNTS_FILE, accounts)
        return accounts

    def add_account(self, account: dict) -> dict:
        accounts = self.list_accounts()
        account_uuid = account.get("uuid") or f"acc_{uuid4().hex[:12]}"
        profile_dir = account.get("profile_dir") or str(BROWSER_PROFILE_DIR / account_uuid)
        item = {
            "uuid": account_uuid,
            "name": account.get("name") or "等待千川登录",
            "platform": "qianchuan",
            "profile_dir": profile_dir,
            "login_url": account.get("login_url") or "https://qianchuan.jinritemai.com/",
            "status": account.get("status") or "unknown",
            "adapter_status": account.get("adapter_status") or "unknown",
            "qianchuan": account.get("qianchuan") or {
                "account_name": "",
                "advertiser_id": "",
                "aavid": "",
                "shop_name": "",
                "source": "",
                "page_url": "",
                "page_title": "",
                "last_fetch_at": "",
                "total_cost": "",
                "net_roi": "",
                "net_gmv": "",
                "net_orders": "",
                "account_balance": "",
            },
            "created_at": account.get("created_at") or now_str(),
            "updated_at": now_str(),
            "last_login_check_at": account.get("last_login_check_at") or account.get("last_check_at") or "",
            "last_error": account.get("last_error") or "",
        }
        Path(profile_dir).mkdir(parents=True, exist_ok=True)
        accounts.append(item)
        self.save_accounts(accounts)
        return item

    def delete_account(self, account_uuid: str) -> bool:
        accounts = self.list_accounts()
        next_accounts = [x for x in accounts if x.get("uuid") != account_uuid]
        if len(next_accounts) == len(accounts):
            return False
        self.save_accounts(next_accounts)
        return True

    def update_account(self, account_uuid: str, fields: dict) -> dict | None:
        accounts = self.list_accounts()
        updated = None
        for account in accounts:
            if account.get("uuid") == account_uuid:
                allowed = {
                    "name",
                    "login_url",
                    "status",
                    "last_login_check_at",
                    "last_error",
                    "profile_dir",
                    "adapter_status",
                    "qianchuan",
                }
                account.update({k: v for k, v in (fields or {}).items() if k in allowed})
                account["updated_at"] = now_str()
                updated = account
                break
        if updated is not None:
            self.save_accounts(accounts)
        return updated

    def normalize_account(self, account: dict) -> dict:
        account = dict(account or {})
        account.setdefault("uuid", f"acc_{uuid4().hex[:12]}")
        account.setdefault("name", "等待千川登录")
        account.setdefault("platform", "qianchuan")
        account.setdefault("profile_dir", str(BROWSER_PROFILE_DIR / account["uuid"]))
        account.setdefault("login_url", "https://qianchuan.jinritemai.com/")
        account.setdefault("status", "unknown")
        account.setdefault("adapter_status", "unknown")
        account.setdefault("created_at", now_str())
        account.setdefault("updated_at", now_str())
        account.setdefault("last_login_check_at", account.get("last_check_at", ""))
        account.setdefault("last_error", "")
        qianchuan = dict(account.get("qianchuan") or {}) if isinstance(account.get("qianchuan"), dict) else {}
        for key in ("account_name", "advertiser_id", "aavid", "shop_name", "source", "page_url", "page_title", "last_fetch_at", "total_cost", "net_roi", "net_gmv", "net_orders", "account_balance"):
            qianchuan.setdefault(key, "")
        if qianchuan.get("net_orders") and not re.fullmatch(r"[-+]?\d+", str(qianchuan.get("net_orders", "")).replace(",", "").strip()):
            qianchuan["net_orders"] = ""
        cost = metric_float(qianchuan.get("total_cost"))
        gmv = metric_float(qianchuan.get("net_gmv"))
        roi = metric_float(qianchuan.get("net_roi"))
        if cost and cost > 0 and gmv is not None:
            computed_roi = gmv / cost
            if roi is None or abs(roi - computed_roi) >= 0.2:
                qianchuan["net_roi"] = format_ratio(computed_roi)
        account["qianchuan"] = qianchuan
        if account.get("name") in {"", "等待千川登录"}:
            display_name = qianchuan.get("account_name") or qianchuan.get("shop_name")
            if display_name:
                account["name"] = display_name
        Path(account["profile_dir"]).mkdir(parents=True, exist_ok=True)
        return account
