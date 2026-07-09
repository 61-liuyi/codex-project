from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config_store import LOG_DIR, fail, ok, read_json
from .logger import log_error, log_info, log_warning
from .qianchuan_network_probe import analyze_probe_files, find_account_candidates, probe_dir_for, save_probe_payload, should_capture_url
from .qianchuan_page_analyzer import analyze_qianchuan_page
from .qianchuan_selectors import get_selectors, selector_list


QIANCHUAN_HOME = "https://qianchuan.jinritemai.com/"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class QianchuanAccountFetcher:
    def __init__(self, account_service):
        self.account_service = account_service

    def fetch(self, account_uuid: str, capture_seconds: int = 8) -> dict:
        return asyncio.run(self.fetch_async(account_uuid, capture_seconds))

    async def fetch_async(self, account_uuid: str, capture_seconds: int = 8) -> dict:
        account = self.account_service.get_account(account_uuid)
        if not account:
            return fail("账号不存在", "ACCOUNT_NOT_FOUND")
        try:
            from playwright.async_api import async_playwright
        except Exception:
            return fail("Playwright 未安装，请先安装依赖", "PLAYWRIGHT_NOT_AVAILABLE")

        selectors = get_selectors()
        login_cfg = selectors.get("login") or {}
        qianchuan = account.get("qianchuan") if isinstance(account.get("qianchuan"), dict) else {}
        aavid = str(qianchuan.get("aavid") or qianchuan.get("advertiser_id") or "").strip()
        page_url = str(qianchuan.get("page_url") or "").strip()
        if page_url and "aavid=" in page_url:
            url = page_url
        elif aavid:
            url = f"{QIANCHUAN_HOME.rstrip('/')}/home?aavid={aavid}&from_qc_login=1"
        else:
            url = login_cfg.get("login_url") or account.get("login_url") or QIANCHUAN_HOME
        profile_dir = Path(account["profile_dir"])
        profile_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = LOG_DIR / "screenshots" / f"{account_uuid}_account_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        probe_dir = probe_dir_for(account_uuid)
        captured = []
        network_fields: dict[str, str] = {}
        rules = read_json("qianchuan_api_rules.json", {})

        state = read_json("app_state.json", {})
        headless = bool(state.get("headless", False))

        async with async_playwright() as p:
            context = await p.chromium.launch_persistent_context(
                str(profile_dir),
                headless=headless,
                viewport={"width": 1400, "height": 900},
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = context.pages[0] if context.pages else await context.new_page()

            async def on_response(response):
                response_url = response.url
                if not should_capture_url(response_url, rules):
                    return
                try:
                    content_type = response.headers.get("content-type", "")
                    if "json" not in content_type and not any(k in response_url.lower() for k in ("api", "ajax", "rpc")):
                        return
                    payload = await response.json()
                    file_path = save_probe_payload(account_uuid, response_url, payload)
                    candidate = find_account_candidates(payload)
                    for key, value in (candidate.get("fields") or {}).items():
                        if value and not network_fields.get(key):
                            network_fields[key] = str(value)
                    captured.append({"url": response_url, "file": file_path, **candidate})
                except Exception:
                    return

            page.on("response", on_response)
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_timeout(max(1000, min(int(capture_seconds), 30) * 1000))
            page_url = page.url
            page_title = await page.title()
            manual_state = await self._manual_state(page)
            dom_state = await self._dom_state(page)
            page_analysis = await analyze_qianchuan_page(page, network_fields=network_fields)
            verify = await self._detect_manual_verify(page)
            await page.screenshot(path=str(screenshot_path), full_page=True)
            await context.close()

        if page_analysis.get("status") == "account_select":
            self.account_service.update_account(account_uuid, {"status": "account_select", "adapter_status": "waiting_account_select", "last_login_check_at": now_str(), "last_error": "等待选择千川账户"})
            return ok({**page_analysis, "screenshot": str(screenshot_path), "probe_dir": str(probe_dir)}, "已登录，等待选择千川账户")

        if page_analysis.get("status") == "logged_in":
            qianchuan = page_analysis.get("qianchuan") or {}
            update = {
                "status": "logged_in",
                "adapter_status": page_analysis.get("adapter_status", "ok"),
                "qianchuan": qianchuan,
                "last_login_check_at": now_str(),
                "last_error": "",
            }
            display_name = qianchuan.get("account_name") or qianchuan.get("shop_name")
            if display_name:
                update["name"] = display_name
            self.account_service.update_account(account_uuid, update)
            log_info(f"千川账号信息抓取成功: {account_uuid} {qianchuan.get('account_name') or qianchuan.get('shop_name') or qianchuan.get('aavid')}")
            return ok({**page_analysis, "screenshot": str(screenshot_path), "probe_dir": str(probe_dir)}, "千川账号信息抓取成功")

        if verify.get("login_required"):
            self.account_service.update_account(account_uuid, {"status": "login_required", "adapter_status": "unknown", "last_login_check_at": now_str(), "last_error": verify["message"]})
            log_warning(f"千川账号需要登录: {account_uuid}")
            return fail(verify["message"], "NEED_MANUAL_LOGIN", {"screenshot": str(screenshot_path), "page_url": page_url, "page_title": page_title, "probe_dir": str(probe_dir)})
        if verify.get("need_manual_verify"):
            self.account_service.update_account(account_uuid, {"status": "need_manual_verify", "adapter_status": "unknown", "last_login_check_at": now_str(), "last_error": verify["message"]})
            log_warning(f"千川账号需要人工验证: {account_uuid}")
            return fail(verify["message"], "NEED_MANUAL_VERIFY", {"screenshot": str(screenshot_path), "page_url": page_url, "page_title": page_title, "probe_dir": str(probe_dir)})

        network_best = self._best_network_candidate(captured) or (analyze_probe_files(account_uuid).get("best") or {})
        merged = self._merge_candidates(network_best.get("fields") or {}, manual_state, dom_state)
        if not merged.get("account_name") and merged.get("shop_name"):
            merged["account_name"] = merged["shop_name"]
        source = "network_api" if self._has_identity(network_best.get("fields") or {}) else ("local_storage" if self._has_identity(manual_state) else ("page_dom" if self._has_identity(dom_state) else ""))

        if merged.get("account_name") or merged.get("advertiser_id") or merged.get("aavid"):
            status = "logged_in"
            adapter_status = "ok" if (merged.get("account_name") and (merged.get("advertiser_id") or merged.get("aavid"))) else "partial"
            qianchuan = {
                "account_name": merged.get("account_name", ""),
                "advertiser_id": merged.get("advertiser_id", ""),
                "aavid": merged.get("aavid", ""),
                "shop_name": merged.get("shop_name", ""),
                "source": source,
                "page_url": page_url,
                "page_title": page_title,
                "last_fetch_at": now_str(),
            }
            display_name = qianchuan.get("account_name") or qianchuan.get("shop_name")
            update = {"status": status, "adapter_status": adapter_status, "qianchuan": qianchuan, "last_login_check_at": now_str(), "last_error": ""}
            if display_name:
                update["name"] = display_name
            self.account_service.update_account(account_uuid, update)
            log_info(f"千川账号信息抓取成功: {account_uuid} {qianchuan.get('account_name') or qianchuan.get('shop_name') or qianchuan.get('advertiser_id')}")
            return ok({"status": status, "adapter_status": adapter_status, **qianchuan, "screenshot": str(screenshot_path), "probe_dir": str(probe_dir)}, "千川账号信息抓取成功")

        self.account_service.update_account(account_uuid, {"status": "logged_in", "adapter_status": "adapter_required", "last_login_check_at": now_str(), "last_error": "未能从千川页面识别到账户信息"})
        log_warning(f"千川页面适配未完成: {account_uuid}")
        return fail("未能从千川页面识别到账户信息，请配置真实页面选择器或使用页面探针捕获接口", "ADAPTER_REQUIRED", {"screenshot": str(screenshot_path), "page_url": page_url, "page_title": page_title, "probe_dir": str(probe_dir)})

    def probe(self, account_uuid: str, seconds: int = 30) -> dict:
        result = self.fetch(account_uuid, capture_seconds=seconds)
        analysis = analyze_probe_files(account_uuid)
        return {"fetch_result": result, **analysis}

    async def _manual_state(self, page) -> dict[str, str]:
        script = """
        () => {
          const dump = {};
          for (const storeName of ['localStorage', 'sessionStorage']) {
            const store = window[storeName];
            for (let i = 0; i < store.length; i += 1) {
              const key = store.key(i);
              const value = store.getItem(key);
              if (/account|advertiser|aavid|shop|user|profile|qianchuan/i.test(key + ' ' + value)) dump[storeName + '.' + key] = value;
            }
          }
          dump.initialState = window.__INITIAL_STATE__ || window.__initialState || null;
          return dump;
        }
        """
        try:
            value = await page.evaluate(script)
        except Exception:
            return {}
        candidate = find_account_candidates(value).get("fields") or {}
        text = json.dumps(value, ensure_ascii=False)
        candidate.setdefault("advertiser_id", self._regex_first(text, r"(?:advertiser[_-]?id|account[_-]?id|adv[_-]?id)[\"':\s]+(\d{5,})"))
        candidate.setdefault("aavid", self._regex_first(text, r"aavid[\"':\s]+(\d{5,})"))
        return {k: v for k, v in candidate.items() if v}

    async def _dom_state(self, page) -> dict[str, str]:
        result: dict[str, str] = {}
        for field, section_key in (
            ("account_name", "account_name_selectors"),
            ("advertiser_id", "account_id_selectors"),
            ("aavid", "aavid_selectors"),
            ("shop_name", "shop_name_selectors"),
        ):
            for selector in selector_list("account", section_key):
                try:
                    locator = page.locator(selector).first
                    if await locator.count():
                        text = (await locator.inner_text(timeout=3000)).strip()
                        if text:
                            result[field] = self._extract_id(text) if field in {"advertiser_id", "aavid"} else text
                            break
                except Exception:
                    continue
        return result

    async def _detect_manual_verify(self, page) -> dict[str, Any]:
        url = page.url.lower()
        title = (await page.title()).lower()
        body = ""
        try:
            body = (await page.locator("body").inner_text(timeout=3000)).lower()
        except Exception:
            pass
        text = f"{url} {title} {body}"
        if "login" in url or "passport" in url or "扫码登录" in body or "请登录" in body:
            return {"login_required": True, "message": "需要人工完成登录或扫码"}
        if any(word in text for word in ("验证码", "安全验证", "风控", "验证身份", "captcha")):
            return {"need_manual_verify": True, "message": "需要人工完成验证码或风控验证"}
        return {}

    def _best_network_candidate(self, captured: list[dict]) -> dict | None:
        best = None
        best_score = 0
        for item in captured:
            fields = item.get("fields") or {}
            score = int(bool(fields.get("account_name"))) + int(bool(fields.get("advertiser_id"))) + int(bool(fields.get("aavid"))) + int(bool(fields.get("shop_name")))
            if score > best_score:
                best = item
                best_score = score
        return best

    def _merge_candidates(self, *items: dict[str, str]) -> dict[str, str]:
        result = {}
        for item in items:
            for key in ("account_name", "advertiser_id", "aavid", "shop_name"):
                if not result.get(key) and item.get(key):
                    result[key] = item[key]
        return result

    def _has_identity(self, item: dict[str, str]) -> bool:
        return bool(item.get("account_name") or item.get("advertiser_id") or item.get("aavid"))

    def _extract_id(self, value: str) -> str:
        match = re.search(r"\d{5,}", value or "")
        return match.group(0) if match else str(value or "").strip()

    def _regex_first(self, text: str, pattern: str) -> str:
        match = re.search(pattern, text or "", re.I)
        return match.group(1) if match else ""
