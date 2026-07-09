from __future__ import annotations

import asyncio
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .config_store import LOG_DIR, fail, ok, read_json
from .logger import log_error, log_info
from .qianchuan_network_probe import find_account_candidates, save_probe_payload, should_capture_url
from .qianchuan_page_analyzer import analyze_qianchuan_page


QIANCHUAN_HOME = "https://qianchuan.jinritemai.com/"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class BrowserService:
    """Owns the interactive Qianchuan login browser.

    One account may only have one persistent Chromium context at a time. This
    avoids the Playwright/profile-lock crash that happens when a manual login
    window is open and another API tries to launch the same user-data-dir.
    """

    def __init__(self, account_service):
        self.account_service = account_service
        self.sessions: dict[str, dict[str, Any]] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def open_login_browser(self, account_uuid: str) -> dict:
        account = self.account_service.get_account(account_uuid)
        if not account:
            return fail("账号不存在", "ACCOUNT_NOT_FOUND")

        with self._lock:
            session = self.sessions.get(account_uuid) or {}
            if session.get("running"):
                return ok(self._public_session(session), "登录浏览器已打开，正在持续监控")
            self.sessions[account_uuid] = {
                "running": True,
                "status": "opening",
                "message": "正在打开登录浏览器",
                "headless": False,
                "visible": True,
                "started_at": now_str(),
            }

        thread = threading.Thread(target=self._run_login_browser_thread, args=(account_uuid, account), daemon=True)
        with self._lock:
            self._threads[account_uuid] = thread
        thread.start()
        log_info(f"已启动登录浏览器线程: {account_uuid}")
        return ok({"status": "opening", "account_uuid": account_uuid}, "正在打开登录浏览器")

    def session_snapshot(self, account_uuid: str) -> dict:
        with self._lock:
            return self._public_session(self.sessions.get(account_uuid) or {})

    def is_session_running(self, account_uuid: str) -> bool:
        with self._lock:
            return bool((self.sessions.get(account_uuid) or {}).get("running"))

    def stop_session(self, account_uuid: str, reason: str = "登录浏览器已关闭") -> None:
        with self._lock:
            session = self.sessions.setdefault(account_uuid, {})
            last_status = session.get("status")
            session.update({"running": False, "status": last_status if last_status == "logged_in" else "closed", "message": reason, "closed_at": now_str()})

    def status(self) -> dict:
        with self._lock:
            return {key: self._public_session(value) for key, value in self.sessions.items()}

    def _public_session(self, session: dict) -> dict:
        return {k: v for k, v in dict(session or {}).items() if k != "thread"}

    def _run_login_browser_thread(self, account_uuid: str, account: dict) -> None:
        try:
            asyncio.run(self._open_login_browser_async(account_uuid, account))
        except Exception as exc:
            message = f"登录浏览器异常: {exc}"
            with self._lock:
                self.sessions[account_uuid] = {
                    "running": False,
                    "status": "browser_error",
                    "message": message,
                    "error": str(exc),
                    "closed_at": now_str(),
                }
                self._threads.pop(account_uuid, None)
            log_error(f"{message} {account_uuid}")

    async def _open_login_browser_async(self, account_uuid: str, account: dict) -> None:
        try:
            from playwright.async_api import async_playwright
        except Exception as exc:
            message = f"Playwright 不可用: {exc}"
            with self._lock:
                self.sessions[account_uuid] = {"running": False, "status": "playwright_unavailable", "message": message, "error": str(exc)}
            log_error(message)
            return

        state = read_json("app_state.json", {})
        silent_mode = bool(state.get("headless", False))
        # Manual login and account selection must always be visible. The
        # global silent/headless flag only applies to background automation.
        headless = False
        profile_dir = Path(account["profile_dir"])
        profile_dir.mkdir(parents=True, exist_ok=True)
        close_reason = "登录浏览器已关闭"
        context = None

        async with async_playwright() as p:
            try:
                network_fields: dict[str, str] = {}
                remembered_choices: list[dict] = []
                context = await p.chromium.launch_persistent_context(
                    str(profile_dir),
                    headless=headless,
                    viewport={"width": 2048, "height": 1152},
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--start-maximized",
                        "--window-position=80,40",
                    ],
                )
                page = context.pages[0] if context.pages else await context.new_page()
                await self._apply_stealth(page)
                if silent_mode:
                    log_info(f"静默运行已开启，但登录浏览器需人工操作，已强制前台打开: {account_uuid}")
            except Exception as exc:
                close_reason = f"登录浏览器启动失败: {exc}"
                with self._lock:
                    self.sessions[account_uuid] = {
                        "running": False,
                        "status": "browser_launch_failed",
                        "message": close_reason,
                        "error": str(exc),
                        "closed_at": now_str(),
                    }
                    self._threads.pop(account_uuid, None)
                log_error(close_reason)
                return

            async def on_response(response):
                if not should_capture_url(response.url):
                    return
                try:
                    content_type = response.headers.get("content-type", "")
                    if "json" not in content_type and not any(k in response.url.lower() for k in ("api", "ajax", "rpc")):
                        return
                    payload = await response.json()
                    save_probe_payload(account_uuid, response.url, payload)
                    fields = find_account_candidates(payload).get("fields") or {}
                    for key, value in fields.items():
                        if value and not network_fields.get(key):
                            network_fields[key] = str(value)
                except Exception:
                    return

            try:
                page.on("response", on_response)
                page.on("close", lambda: self.stop_session(account_uuid, "登录浏览器页面已关闭"))
                context.on("close", lambda: self.stop_session(account_uuid, "登录浏览器已关闭"))
                await page.goto(account.get("login_url") or QIANCHUAN_HOME, wait_until="domcontentloaded")
                logged_once = False
                with self._lock:
                    self.sessions[account_uuid] = {
                        "running": True,
                        "status": "opened",
                        "message": "登录浏览器已打开",
                        "headless": False,
                        "visible": True,
                        "opened_at": now_str(),
                        "url": page.url,
                    }

                while True:
                    await asyncio.sleep(2)
                    with self._lock:
                        session = self.sessions.get(account_uuid) or {}
                        if not session.get("running"):
                            close_reason = session.get("message") or close_reason
                            break
                    if page.is_closed():
                        close_reason = "登录浏览器页面已关闭"
                        break

                    try:
                        analysis = await analyze_qianchuan_page(page, network_fields=network_fields, remembered_choices=remembered_choices)
                        if analysis.get("account_choices"):
                            remembered_choices = analysis["account_choices"]

                        update = {
                            "status": analysis.get("status", "unknown"),
                            "adapter_status": analysis.get("adapter_status", "unknown"),
                            "last_login_check_at": now_str(),
                            "last_error": "" if analysis.get("status") in {"logged_in", "account_select"} else analysis.get("message", ""),
                        }
                        qianchuan = analysis.get("qianchuan") or {}
                        if qianchuan:
                            current = self.account_service.get_account(account_uuid) or account
                            update["qianchuan"] = {**(current.get("qianchuan") or {}), **qianchuan}
                            display_name = qianchuan.get("account_name") or qianchuan.get("shop_name")
                            if display_name:
                                update["name"] = display_name
                        self.account_service.update_account(account_uuid, update)

                        with self._lock:
                            session = self.sessions.setdefault(account_uuid, {})
                            session.update(
                                {
                                    "running": True,
                                    "url": page.url,
                                    "status": analysis.get("status"),
                                    "message": analysis.get("message"),
                                    "headless": False,
                                    "visible": True,
                                    "last_analysis": analysis,
                                    "last_seen_at": now_str(),
                                }
                            )

                        if analysis.get("status") == "logged_in" and not logged_once:
                            logged_once = True
                            log_info(f"千川账号登录成功并已自动抓取信息: {account_uuid} {qianchuan.get('account_name') or qianchuan.get('shop_name') or qianchuan.get('aavid')}")
                    except Exception as exc:
                        text = str(exc)
                        if "closed" in text.lower() or "target" in text.lower():
                            close_reason = "登录浏览器已关闭"
                            break
                        with self._lock:
                            session = self.sessions.setdefault(account_uuid, {})
                            session.update({"status": "monitor_error", "message": text, "error": text})
                        log_error(f"登录浏览器监控异常 {account_uuid}: {exc}")
            finally:
                try:
                    if context:
                        await context.close()
                except Exception:
                    pass
                with self._lock:
                    session = self.sessions.setdefault(account_uuid, {})
                    last_status = session.get("status")
                    session.update(
                        {
                            "running": False,
                            "status": last_status if last_status == "logged_in" else "closed",
                            "message": close_reason,
                            "closed_at": now_str(),
                        }
                    )
                    self._threads.pop(account_uuid, None)
                log_info(f"登录浏览器会话结束: {account_uuid} {close_reason}")

    async def check_login(self, account_uuid: str) -> dict:
        snapshot = self.session_snapshot(account_uuid)
        if snapshot.get("running"):
            return ok(snapshot, "登录浏览器正在监控中，请在打开的千川窗口完成登录/选择账户")

        account = self.account_service.get_account(account_uuid)
        if not account:
            return fail("账号不存在", "ACCOUNT_NOT_FOUND")
        try:
            from playwright.async_api import async_playwright
        except Exception:
            return fail("Playwright 不可用，请先安装依赖", "PLAYWRIGHT_NOT_AVAILABLE")

        profile_dir = Path(account["profile_dir"])
        profile_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = LOG_DIR / "screenshots" / f"{account_uuid}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        try:
            async with async_playwright() as p:
                context = await p.chromium.launch_persistent_context(
                    str(profile_dir),
                    headless=True,
                    viewport={"width": 1365, "height": 768},
                )
                page = context.pages[0] if context.pages else await context.new_page()
                await self._apply_stealth(page)
                await page.goto(account.get("login_url") or QIANCHUAN_HOME, wait_until="domcontentloaded")
                analysis = await analyze_qianchuan_page(page)
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await context.close()
            if analysis.get("status") == "logged_in":
                return ok({**analysis, "screenshot": str(screenshot_path)}, "登录状态正常")
            return fail(analysis.get("message") or "需要人工登录", "NEED_MANUAL_LOGIN", {**analysis, "screenshot": str(screenshot_path)})
        except Exception as exc:
            log_error(f"检查登录失败 {account_uuid} {exc}")
            return fail("检查登录失败；如果登录窗口已打开，请不要同时点击抓取/检查", "PAGE_CHECK_FAILED", {"detail": str(exc), "screenshot": str(screenshot_path)})

    async def with_page(self, account_uuid: str, url: str, action):
        if self.is_session_running(account_uuid):
            return fail("该账号登录浏览器正在打开，请先关闭登录窗口后再执行真实页面动作", "LOGIN_BROWSER_RUNNING")
        account = self.account_service.get_account(account_uuid)
        if not account:
            return fail("账号不存在", "ACCOUNT_NOT_FOUND")
        try:
            from playwright.async_api import async_playwright
        except Exception:
            return fail("Playwright 不可用，请先安装依赖", "PLAYWRIGHT_NOT_AVAILABLE")

        profile_dir = Path(account["profile_dir"])
        profile_dir.mkdir(parents=True, exist_ok=True)
        screenshot_path = LOG_DIR / "screenshots" / f"{account_uuid}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        state = read_json("app_state.json", {})
        headless = bool(state.get("headless", False))
        try:
            async with async_playwright() as p:
                context = await p.chromium.launch_persistent_context(
                    str(profile_dir),
                    headless=headless,
                    viewport={"width": 2048, "height": 1152},
                    args=["--disable-blink-features=AutomationControlled"],
                )
                page = context.pages[0] if context.pages else await context.new_page()
                await self._apply_stealth(page)
                await page.goto(url or account.get("login_url") or QIANCHUAN_HOME, wait_until="domcontentloaded")
                result = await action(page)
                if isinstance(result, dict):
                    result.setdefault("page_url", page.url)
                    result.setdefault("page_title", await page.title())
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await context.close()
                if isinstance(result, dict):
                    result.setdefault("screenshot", str(screenshot_path))
                return result
        except Exception as exc:
            log_error(f"千川页面动作失败: {account_uuid} {exc}")
            return fail("千川页面动作失败，已记录错误", "QIANCHUAN_PAGE_ACTION_FAILED", {"detail": str(exc), "screenshot": str(screenshot_path)})

    async def _apply_stealth(self, page) -> None:
        try:
            from playwright_stealth import Stealth

            await Stealth().apply_stealth_async(page)
        except Exception as exc:
            log_info(f"playwright_stealth 未启用: {exc}")
