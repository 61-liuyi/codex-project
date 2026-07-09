from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import eel

from app.account_service import AccountService
from app.alert_service import AlertService
from app.browser_service import BrowserService
from app.config_store import DATA_DIR, ROOT_DIR, config_file_status, fail, initialize_data_files, ok, read_json, write_json
from app.diagnostics import export_diagnostic_report
from app.feishu_event_service import FeishuEventService
from app.feishu_id_helper import FeishuIdHelper
from app.feishu_service import FeishuService
from app.logger import clear_logs, export_logs, get_logs, log_error, log_info
from app.material_library import MaterialLibrary
from app.material_name_parser import MaterialNameParser
from app.qianchuan_client import QianchuanClient
from app.qianchuan_account_fetcher import QianchuanAccountFetcher
from app.qianchuan_video_library import QianchuanVideoLibraryService
from app.qianchuan_network_probe import get_api_rules, get_probe_result, save_api_rules
from app.qianchuan_upload_result_store import list_upload_runs
from app.report_service import ReportService
from app.scheduler import AppScheduler
from app.smart_material_service import SmartMaterialService


initialize_data_files()

account_service = AccountService()
browser_service = BrowserService(account_service)
qianchuan_client = QianchuanClient(browser_service)
qianchuan_account_fetcher = QianchuanAccountFetcher(account_service)
qianchuan_video_library_service = QianchuanVideoLibraryService(account_service, browser_service)
feishu_service = FeishuService()
report_service = ReportService(account_service, qianchuan_client, feishu_service)
alert_service = AlertService(account_service, feishu_service, qianchuan_client)
material_library = MaterialLibrary()
material_parser = MaterialNameParser()
smart_material_service = SmartMaterialService(material_library, qianchuan_client, feishu_service, qianchuan_video_library_service)
scheduler = AppScheduler(report_service, alert_service, smart_material_service)


def real_action_confirmed(payload=None) -> bool:
    payload = payload or {}
    return payload.get("confirm_real_action") is True and payload.get("confirm_text") == "确认真实执行"


def require_real_confirmation(payload=None):
    if not real_action_confirmed(payload):
        return fail("真实执行需要二次确认", "CONFIRM_REQUIRED")
    return None


def result_response(result: dict, success_message: str = ""):
    if result.get("ok") is False:
        return result
    if result.get("status") in {"failed", "error"}:
        return fail(result.get("error") or result.get("message") or "执行失败", result.get("error_code") or "REAL_EXECUTION_FAILED", result)
    return ok(result, success_message)


def handle_feishu_command(action: str, info: dict) -> str:
    if action == "status":
        status = py_get_app_status().get("data", {})
        return "\n".join(
            [
                "【智贸千川控制台｜状态】",
                f"调度器：{'运行中' if status.get('scheduler', {}).get('running') else '已停止'}",
                f"千川账号：{status.get('account_count', 0)} 个",
                f"今日飞书：{status.get('today_feishu_messages', 0)} 条",
            ]
        )
    if action == "report":
        res = report_service.run_once({})
        return f"【智贸千川控制台｜系统通知】\n日报执行：{res.get('status')}\n{res.get('error', '')}"
    if action == "alert":
        res = alert_service.run_once({})
        return f"【智贸千川控制台｜系统通知】\n预警执行：{res.get('status')}\n{res.get('error', '')}"
    if action == "material_status":
        rows = smart_material_service.list_runs(5)
        return "【智贸千川控制台｜素材通知】\n" + "\n".join([f"{x.get('type')} {x.get('status')} {x.get('started_at')}" for x in rows])
    if action == "runs":
        rows = report_service.list_runs(3) + alert_service.list_runs(3) + smart_material_service.list_runs(3)
        return "【智贸千川控制台｜运行记录】\n" + "\n".join([f"{x.get('type')} {x.get('status')} {x.get('started_at') or x.get('sent_at')}" for x in rows])
    if action == "start_scheduler":
        res = scheduler.start(confirmed=True)
        return f"【智贸千川控制台｜系统通知】\n启动调度：{res.get('message') or res.get('error') or res.get('running')}"
    if action == "stop_scheduler":
        res = scheduler.stop()
        return f"【智贸千川控制台｜系统通知】\n停止调度：{res.get('running')}"
    return "【智贸千川控制台｜帮助】\n可用指令：状态、日报、预警、素材状态、运行记录、启动调度、停止调度、帮助"


def handle_feishu_command_clean(action: str, info: dict) -> str:
    if action == "status":
        status = py_get_app_status().get("data", {})
        return "\n".join(
            [
                "【智贸千川控制台｜状态】",
                f"调度器：{'运行中' if status.get('scheduler', {}).get('running') else '已停止'}",
                f"飞书长连接：{status.get('feishu_event', {}).get('status', 'unknown')}",
                f"千川账号：{status.get('account_count', 0)} 个",
                f"今日飞书消息：{status.get('today_feishu_messages', 0)} 条",
            ]
        )
    if action == "report":
        res = report_service.run_once({})
        return f"【智贸千川控制台｜千川日报】\n日报执行：{res.get('status') or ('成功' if res.get('ok') else '失败')}\n{res.get('error', '')}"
    if action == "alert":
        res = alert_service.run_once({})
        return f"【智贸千川控制台｜千川预警】\n预警执行：{res.get('status') or ('成功' if res.get('ok') else '失败')}\n{res.get('error', '')}"
    if action == "material_status":
        rows = smart_material_service.list_runs(5)
        body = "\n".join([f"{x.get('type')} {x.get('status')} {x.get('started_at')}" for x in rows]) or "暂无素材运行记录"
        return "【智贸千川控制台｜素材通知】\n" + body
    if action == "runs":
        rows = report_service.list_runs(3) + alert_service.list_runs(3) + smart_material_service.list_runs(3)
        body = "\n".join([f"{x.get('type')} {x.get('status')} {x.get('started_at') or x.get('sent_at')}" for x in rows]) or "暂无运行记录"
        return "【智贸千川控制台｜运行记录】\n" + body
    if action == "start_scheduler":
        res = scheduler.start(confirmed=True)
        return f"【智贸千川控制台｜系统通知】\n启动调度：{res.get('message') or res.get('error') or res.get('running')}"
    if action == "stop_scheduler":
        res = scheduler.stop()
        return f"【智贸千川控制台｜系统通知】\n停止调度：{'已停止' if not res.get('running') else '仍在运行'}"
    return "【智贸千川控制台｜帮助】\n可用指令：\n状态\n日报\n预警\n素材状态\n运行记录\n启动调度\n停止调度\n帮助"


def handle_feishu_command_fixed(action: str, info: dict) -> str:
    if action == "status":
        status = py_get_app_status().get("data", {})
        return "\n".join(
            [
                "【智贸千川控制台｜状态】",
                f"调度器：{'运行中' if status.get('scheduler', {}).get('running') else '已停止'}",
                f"飞书长连接：{status.get('feishu_event', {}).get('status', 'unknown')}",
                f"千川账号：{status.get('account_count', 0)} 个",
                f"今日飞书消息：{status.get('today_feishu_messages', 0)} 条",
            ]
        )
    if action == "report":
        res = report_service.run_once({})
        state = res.get("status") or ("成功" if res.get("ok") else "失败")
        return f"【智贸千川控制台｜千川日报】\n日报执行：{state}\n{res.get('error', '')}"
    if action == "alert":
        res = alert_service.run_once({})
        state = res.get("status") or ("成功" if res.get("ok") else "失败")
        return f"【智贸千川控制台｜千川预警】\n预警执行：{state}\n{res.get('error', '')}"
    if action == "material_status":
        rows = smart_material_service.list_runs(5)
        body = "\n".join([f"{x.get('type')} {x.get('status')} {x.get('started_at')}" for x in rows]) or "暂无素材运行记录"
        return "【智贸千川控制台｜素材通知】\n" + body
    if action == "runs":
        rows = report_service.list_runs(3) + alert_service.list_runs(3) + smart_material_service.list_runs(3)
        body = "\n".join([f"{x.get('type')} {x.get('status')} {x.get('started_at') or x.get('sent_at')}" for x in rows]) or "暂无运行记录"
        return "【智贸千川控制台｜运行记录】\n" + body
    if action == "start_scheduler":
        res = scheduler.start(confirmed=True)
        return f"【智贸千川控制台｜系统通知】\n启动调度：{res.get('message') or res.get('error') or res.get('running')}"
    if action == "stop_scheduler":
        res = scheduler.stop()
        return f"【智贸千川控制台｜系统通知】\n停止调度：{'已停止' if not res.get('running') else '仍在运行'}"
    return "【智贸千川控制台｜帮助】\n可用指令：\n状态\n日报\n预警\n素材状态\n运行记录\n启动调度\n停止调度\n帮助"


feishu_event_service = FeishuEventService(feishu_service, feishu_service.message_service, handle_feishu_command_fixed)
feishu_id_helper = FeishuIdHelper(feishu_service.config_service)


def run_async(coro):
    return asyncio.run(coro)


def api_guard(fn):
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            log_error(f"API 异常 {fn.__name__}: {exc}")
            return fail("接口执行失败", "API_EXCEPTION", {"detail": str(exc)})

    wrapper.__name__ = fn.__name__
    return wrapper


@eel.expose
@api_guard
def py_get_app_status():
    accounts = account_service.list_accounts()
    report_config = report_service.get_config()
    alert_config = alert_service.get_config()
    smart_config = smart_material_service.get_config()
    state = read_json("app_state.json", {})
    report_count = 1 if report_config.get("enabled") else 0
    alert_count = 1 if alert_config.get("enabled") else 0
    smart_count = 1 if smart_config.get("enabled") else 0
    return ok(
        {
            "app_name": "智贸千川控制台",
            "version": "0.1.0",
            "started_at": state.get("last_started_at", ""),
            "account_count": len(accounts),
            "report_enabled_count": report_count,
            "alert_enabled_count": alert_count,
            "smart_material_task_count": smart_count,
            "today_feishu_messages": int(state.get("today_feishu_messages") or 0),
            "headless": bool(state.get("headless", False)),
            "scheduler": scheduler.status(),
            "feishu_event": feishu_event_service.status(),
            "browser_sessions": browser_service.status(),
        }
    )


@eel.expose
@api_guard
def py_set_headless_mode(enabled):
    state = read_json("app_state.json", {})
    state["headless"] = bool(enabled)
    write_json("app_state.json", state)
    mode = (
        "静默运行已开启，后续自动化抓取/上传浏览器将在后台运行；新增账号登录窗口仍会前台显示"
        if state["headless"]
        else "静默运行已关闭，后续自动化抓取/上传浏览器会显示窗口；新增账号登录窗口始终前台显示"
    )
    log_info(mode)
    return ok({"headless": state["headless"]}, mode)


@eel.expose
@api_guard
def py_get_logs(limit=200):
    return ok(get_logs(limit))


@eel.expose
@api_guard
def py_clear_logs():
    clear_logs()
    return ok([], "系统日志已清空")


@eel.expose
@api_guard
def py_export_logs():
    return ok(export_logs(), "系统日志已导出")


@eel.expose
@api_guard
def py_open_data_dir():
    if sys.platform.startswith("win"):
        os.startfile(str(DATA_DIR))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(DATA_DIR)])
    else:
        subprocess.Popen(["xdg-open", str(DATA_DIR)])
    return ok({"path": str(DATA_DIR)})


@eel.expose
@api_guard
def py_get_config_file_status():
    return ok(config_file_status())


@eel.expose
@api_guard
def py_get_accounts():
    return ok(account_service.list_accounts())


@eel.expose
@api_guard
def py_add_account(account):
    item = account_service.add_account(account or {})
    log_info(f"新增千川账号: {item.get('name')} {item.get('uuid')}")
    open_result = browser_service.open_login_browser(item.get("uuid"))
    return ok({"account": item, "login": open_result}, "账号已添加，正在打开千川登录窗口")


@eel.expose
@api_guard
def py_delete_account(account_uuid):
    if account_service.delete_account(account_uuid):
        log_info(f"删除千川账号: {account_uuid}")
        return ok({"uuid": account_uuid}, "账号已删除")
    return fail("账号不存在", "ACCOUNT_NOT_FOUND")


@eel.expose
@api_guard
def py_update_account(account_uuid, fields):
    updated = account_service.update_account(account_uuid, fields or {})
    if not updated:
        return fail("账号不存在", "ACCOUNT_NOT_FOUND")
    return ok(updated, "账号已更新")


@eel.expose
@api_guard
def py_open_login_browser(account_uuid):
    return browser_service.open_login_browser(account_uuid)


@eel.expose
@api_guard
def py_check_account_login(account_uuid):
    if browser_service.is_session_running(account_uuid):
        return ok(browser_service.session_snapshot(account_uuid), "登录浏览器正在监控中，请在千川窗口完成登录/选择账户")
    result = qianchuan_account_fetcher.fetch(account_uuid, capture_seconds=5)
    if result.get("ok"):
        account_service.update_account(
            account_uuid,
            {"status": result.get("data", {}).get("status", "logged_in"), "adapter_status": result.get("data", {}).get("adapter_status", "ok"), "last_login_check_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "last_error": ""},
        )
    else:
        error = result.get("error")
        status = "login_required" if error == "NEED_MANUAL_LOGIN" else ("need_manual_verify" if error == "NEED_MANUAL_VERIFY" else ("adapter_required" if error == "ADAPTER_REQUIRED" else "fetch_failed"))
        account_service.update_account(
            account_uuid,
            {"status": status, "adapter_status": "adapter_required" if error == "ADAPTER_REQUIRED" else "unknown", "last_login_check_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "last_error": result.get("message")},
        )
    return result


@eel.expose
@api_guard
def py_refresh_account_info(account_uuid):
    return py_fetch_qianchuan_account_info(account_uuid)


@eel.expose
@api_guard
def py_fetch_qianchuan_account_info(account_uuid):
    if browser_service.is_session_running(account_uuid):
        snapshot = browser_service.session_snapshot(account_uuid)
        analysis = snapshot.get("last_analysis") or {}
        qianchuan = analysis.get("qianchuan") or {}
        if qianchuan:
            current = account_service.get_account(account_uuid) or {}
            update = {
                "status": analysis.get("status", current.get("status") or "logged_in"),
                "adapter_status": analysis.get("adapter_status", current.get("adapter_status") or "ok"),
                "qianchuan": {**(current.get("qianchuan") or {}), **qianchuan},
                "last_login_check_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "last_error": "",
            }
            if qianchuan.get("account_name"):
                update["name"] = qianchuan["account_name"]
            account_service.update_account(account_uuid, update)
        return ok(snapshot, "登录浏览器正在监控中，已同步当前识别结果")
    return qianchuan_account_fetcher.fetch(account_uuid, capture_seconds=10)


@eel.expose
@api_guard
def py_refresh_qianchuan_realtime(account_uuid=""):
    accounts = account_service.list_accounts()
    if account_uuid:
        accounts = [x for x in accounts if x.get("uuid") == account_uuid]
    else:
        accounts = [x for x in accounts if x.get("status") in {"logged_in", "account_select", "unknown", "fetch_failed"}]
    results = []
    for account in accounts[:10]:
        uuid = account.get("uuid")
        if not uuid:
            continue
        if browser_service.is_session_running(uuid):
            snap = py_fetch_qianchuan_account_info(uuid)
            results.append({"account_uuid": uuid, "mode": "login_browser_snapshot", "result": snap})
            continue
        result = qianchuan_account_fetcher.fetch(uuid, capture_seconds=5)
        results.append({"account_uuid": uuid, "mode": "page_fetch", "result": result})
    return ok({"count": len(results), "results": results}, "千川账号实时数据刷新完成")


@eel.expose
@api_guard
def py_start_qianchuan_api_probe(account_uuid, seconds=30):
    return ok(qianchuan_account_fetcher.probe(account_uuid, int(seconds or 30)), "页面探针完成")


@eel.expose
@api_guard
def py_get_qianchuan_api_probe_result(account_uuid):
    return ok(get_probe_result(account_uuid))


@eel.expose
@api_guard
def py_save_qianchuan_api_rules(rules):
    return ok(save_api_rules(rules or {}), "千川 API 规则已保存")


@eel.expose
@api_guard
def py_get_qianchuan_api_rules():
    return ok(get_api_rules())


@eel.expose
@api_guard
def py_get_feishu_config():
    return ok(feishu_service.get_config())


@eel.expose
@api_guard
def py_get_feishu_config_masked():
    return ok(feishu_service.get_config_masked())


@eel.expose
@api_guard
def py_save_feishu_config(config):
    return ok(feishu_service.save_config(config or {}), "飞书配置已保存")


@eel.expose
@api_guard
def py_test_feishu_target(target):
    result = feishu_service.test_target(target or {})
    if result.get("ok"):
        return ok(result, "飞书测试消息已发送")
    return fail(result.get("message") or "飞书测试失败", result.get("error") or "FEISHU_TEST_FAILED", result)


@eel.expose
@api_guard
def py_send_feishu_message_test(payload):
    payload = payload or {}
    if payload.get("target"):
        result = feishu_service.message_service.send_target(
            payload.get("target") or {},
            payload.get("content") or "【智贸千川控制台｜测试】message/create 主动发送成功",
            usage="system",
        )
    else:
        result = feishu_service.message_service.send_message(
            payload.get("receive_id_type") or "chat_id",
            payload.get("receive_id") or "",
            payload.get("msg_type") or "text",
            payload.get("content") or "【智贸千川控制台｜测试】message/create 主动发送成功",
            usage=payload.get("usage") or "system",
            target_id=payload.get("target_id") or "",
        )
    return ok(result, result.get("message", "")) if result.get("ok") else fail(result.get("message") or "飞书主动消息发送失败", result.get("error") or "FEISHU_MESSAGE_CREATE_FAILED", result)


@eel.expose
@api_guard
def py_reply_feishu_message_test(payload):
    payload = payload or {}
    message_id = payload.get("message_id") or feishu_id_helper.recent_ids().get("last_message_id")
    result = feishu_service.message_service.reply_message(
        message_id,
        payload.get("msg_type") or "text",
        payload.get("content") or "【智贸千川控制台｜回复测试】message/reply 成功",
    )
    return ok(result, result.get("message", "")) if result.get("ok") else fail(result.get("message") or "飞书回复消息失败", result.get("error") or "FEISHU_MESSAGE_REPLY_FAILED", result)


@eel.expose
@api_guard
def py_get_recent_feishu_ids():
    return ok(feishu_id_helper.recent_ids())


@eel.expose
@api_guard
def py_save_recent_feishu_id_as_target(payload):
    result = feishu_id_helper.save_recent_id_as_target(payload or {})
    return ok(result.get("data", {}), result.get("message", "")) if result.get("ok") else fail(result.get("message") or "保存飞书目标失败", result.get("error") or "SAVE_FEISHU_TARGET_FAILED", result.get("data"))


@eel.expose
@api_guard
def py_run_feishu_connection_check():
    config = feishu_service.get_config()
    ids = feishu_id_helper.recent_ids()
    status = feishu_event_service.status()
    checks = {
        "app_info": "success" if config.get("app", {}).get("app_id") and config.get("app", {}).get("app_secret") else "missing",
        "event_client": status.get("status", "stopped"),
        "last_event": "received" if ids.get("last_event_at") else "waiting",
        "last_message_id": ids.get("last_message_id", ""),
        "reply_capability": "ready" if ids.get("last_message_id") else "waiting_message",
        "create_capability": "ready" if feishu_service.resolve_targets(None, "system") else "target_missing",
        "default_report_target": "configured" if feishu_service.resolve_targets(None, "report") else "missing",
        "default_alert_target": "configured" if feishu_service.resolve_targets(None, "alert") else "missing",
        "default_material_target": "configured" if feishu_service.resolve_targets(None, "material") else "missing",
        "warnings": [],
    }
    if checks["app_info"] != "success":
        checks["warnings"].append("请先填写 App ID 和 App Secret")
    if checks["last_event"] != "received":
        checks["warnings"].append("请启动长连接后，在飞书里给机器人发送“帮助”")
    if checks["create_capability"] != "ready":
        checks["warnings"].append("请把最近收到的群聊或用户一键保存为主动消息目标")
    return ok(checks, "飞书连通性检查完成")


@eel.expose
@api_guard
def py_start_feishu_event_client():
    return feishu_event_service.start()


@eel.expose
@api_guard
def py_stop_feishu_event_client():
    return feishu_event_service.stop()


@eel.expose
@api_guard
def py_get_feishu_event_status():
    return ok(feishu_event_service.status())


@eel.expose
@api_guard
def py_get_feishu_event_runs(limit=100):
    return ok(feishu_event_service.list_runs(limit))


@eel.expose
@api_guard
def py_clear_feishu_event_runs():
    feishu_event_service.clear_runs()
    return ok([], "飞书事件记录已清空")


@eel.expose
@api_guard
def py_get_report_config():
    return ok(report_service.get_config())


@eel.expose
@api_guard
def py_save_report_config(config):
    return ok(report_service.save_config(config or {}), "日报配置已保存")


@eel.expose
@api_guard
def py_preview_report(payload=None):
    return report_service.preview(payload or {})


@eel.expose
@api_guard
def py_run_report_once(payload=None):
    confirm_error = require_real_confirmation(payload or {})
    if confirm_error:
        return confirm_error
    return result_response(report_service.run_once(payload or {}), "日报真实执行完成")


@eel.expose
@api_guard
def py_get_report_runs(limit=50):
    return ok(report_service.list_runs(limit))


@eel.expose
@api_guard
def py_clear_report_runs():
    report_service.clear_runs()
    return ok([], "日报运行记录已清空")


@eel.expose
@api_guard
def py_get_alert_config():
    return ok(alert_service.get_config())


@eel.expose
@api_guard
def py_save_alert_config(config):
    return ok(alert_service.save_config(config or {}), "预警配置已保存")


@eel.expose
@api_guard
def py_preview_alert_check(payload=None):
    return alert_service.preview(payload or {})


@eel.expose
@api_guard
def py_run_alert_check_once(payload=None):
    confirm_error = require_real_confirmation(payload or {})
    if confirm_error:
        return confirm_error
    return result_response(alert_service.run_once(payload or {}), "预警真实执行完成")


@eel.expose
@api_guard
def py_get_alert_runs(limit=50):
    return ok(alert_service.list_runs(limit))


@eel.expose
@api_guard
def py_clear_alert_runs():
    alert_service.clear_runs()
    return ok([], "预警运行记录已清空")


@eel.expose
@api_guard
def py_get_material_config():
    return ok(material_library.get_config())


@eel.expose
@api_guard
def py_save_material_config(config):
    return ok(material_library.save_config(config or {}), "素材配置已保存")


@eel.expose
@api_guard
def py_select_material_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        folder = filedialog.askdirectory(title="选择素材文件夹")
        root.destroy()
        return ok({"folder": folder})
    except Exception as exc:
        return fail("打开文件夹选择器失败", "SELECT_FOLDER_FAILED", {"detail": str(exc)})


@eel.expose
@api_guard
def py_scan_material_library(payload):
    result = material_library.scan(payload or {})
    return ok(result, result.get("message", "扫描完成")) if result.get("ok") else fail(result.get("message"), "SCAN_FAILED", result)


@eel.expose
@api_guard
def py_get_material_registry():
    return ok(material_library.registry())


@eel.expose
@api_guard
def py_test_material_name_parse(file_name_or_path):
    return ok(material_parser.parse(file_name_or_path or ""))


@eel.expose
@api_guard
def py_get_smart_material_config():
    return ok(smart_material_service.get_config())


@eel.expose
@api_guard
def py_save_smart_material_config(config):
    return ok(smart_material_service.save_config(config or {}), "智能上素材配置已保存")


@eel.expose
@api_guard
def py_get_qianchuan_plans(account_uuid):
    result = run_async(qianchuan_client.fetch_plan_list(account_uuid))
    if result.get("ok"):
        return ok(result.get("data", result))
    return result


@eel.expose
@api_guard
def py_get_plan_product_links(account_uuid, plan_id):
    result = run_async(qianchuan_client.fetch_plan_product_links(account_uuid, plan_id))
    if result.get("ok"):
        return ok(result.get("data", result))
    return result


@eel.expose
@api_guard
def py_get_plan_product_links_batch(account_uuid, plans):
    result = run_async(qianchuan_client.fetch_plan_product_links_batch(account_uuid, plans or []))
    if result.get("ok"):
        return ok(result.get("data", result))
    return result


@eel.expose
@api_guard
def py_fetch_qianchuan_video_library(account_uuid, payload=None):
    result = qianchuan_video_library_service.fetch(account_uuid, payload or {})
    return result


@eel.expose
@api_guard
def py_fetch_qianchuan_material_tags(account_uuid, payload=None):
    result = qianchuan_video_library_service.fetch_tags(account_uuid, payload or {})
    return result


@eel.expose
@api_guard
def py_get_qianchuan_video_library(account_uuid="", limit=500):
    return ok(qianchuan_video_library_service.list_items(account_uuid or "", int(limit or 500)))


@eel.expose
@api_guard
def py_get_plan_link_tag_mappings():
    return ok(smart_material_service.get_mapping())


@eel.expose
@api_guard
def py_save_plan_link_tag_mapping(mapping):
    return ok(smart_material_service.save_mapping(mapping or {}), "标签链接映射已保存")


@eel.expose
@api_guard
def py_preview_smart_material_selection(payload):
    return smart_material_service.preview_selection(payload or {})


@eel.expose
@api_guard
def py_run_smart_material_once(payload):
    payload = payload or {}
    confirm_error = require_real_confirmation(payload)
    if confirm_error:
        return confirm_error
    return result_response(smart_material_service.run_once(payload), "智能上素材真实执行完成")


@eel.expose
@api_guard
def py_upload_material_to_plan(payload):
    payload = payload or {}
    confirm_error = require_real_confirmation(payload)
    if confirm_error:
        return confirm_error
    return result_response(smart_material_service.upload_materials(payload), "素材上传执行完成")


@eel.expose
@api_guard
def py_get_upload_runs(limit=100):
    return ok(list_upload_runs(limit))


@eel.expose
@api_guard
def py_preview_product_link_material_sync(payload=None):
    return result_response(smart_material_service.preview_product_link_material_sync(payload or {}), "商品入口素材同步预览完成")


@eel.expose
@api_guard
def py_run_product_link_material_sync(payload=None):
    payload = payload or {}
    confirm_error = require_real_confirmation(payload)
    if confirm_error:
        return confirm_error
    return result_response(smart_material_service.run_product_link_material_sync(payload), "商品入口素材同步执行完成")


@eel.expose
@api_guard
def py_check_material_review_once(payload):
    confirm_error = require_real_confirmation(payload or {})
    if confirm_error:
        return confirm_error
    return result_response(smart_material_service.check_review_once(payload or {}), "不过审检测真实执行完成")


@eel.expose
@api_guard
def py_run_material_cleanup_once(payload):
    payload = payload or {}
    confirm_error = require_real_confirmation(payload)
    if confirm_error:
        return confirm_error
    return result_response(smart_material_service.cleanup_once(payload), "低消耗素材清理真实执行完成")


@eel.expose
@api_guard
def py_get_smart_material_runs(limit=50):
    return ok(smart_material_service.list_runs(limit))


@eel.expose
@api_guard
def py_clear_smart_material_runs():
    smart_material_service.clear_runs()
    return ok([], "智能上素材运行记录已清空")


@eel.expose
@api_guard
def py_get_scheduler_status():
    return ok(scheduler.status())


@eel.expose
@api_guard
def py_start_scheduler(payload=None):
    confirm_error = require_real_confirmation(payload or {})
    if confirm_error:
        return confirm_error
    result = scheduler.start(confirmed=True)
    if result.get("ok") is False:
        return result
    return ok(result, "调度器已启动")


@eel.expose
@api_guard
def py_stop_scheduler():
    return ok(scheduler.stop(), "调度器已停止")


@eel.expose
@api_guard
def py_get_qianchuan_selectors():
    return ok(read_json("qianchuan_selectors.json", {}))


@eel.expose
@api_guard
def py_save_qianchuan_selectors(config):
    write_json("qianchuan_selectors.json", config or {})
    return ok(config or {}, "千川页面选择器配置已保存")


@eel.expose
@api_guard
def py_run_system_self_check():
    checks = []
    checks.append({"name": "配置文件", "ok": True, "data": config_file_status()})
    checks.append({"name": "飞书配置", "ok": bool(feishu_service.resolve_targets()), "message": "至少需要一个启用的飞书目标"})
    accounts = account_service.list_accounts()
    checks.append({"name": "千川账号", "ok": bool(accounts), "message": "至少需要一个千川账号"})
    selectors = read_json("qianchuan_selectors.json", {})
    plans = selectors.get("plans") or {}
    materials = selectors.get("materials") or {}
    checks.append({"name": "千川计划选择器", "ok": bool(plans.get("plan_row")), "message": "至少需要配置 plans.plan_row"})
    checks.append({"name": "千川视频库选择器", "ok": bool(materials.get("video_library_button") and materials.get("video_result_row") and materials.get("add_selected_button")), "message": "平台视频库添加素材至少需要 video_library_button/video_result_row/add_selected_button"})
    return ok({"checks": checks, "passed": all(x.get("ok") for x in checks)})


@eel.expose
@api_guard
def py_run_full_chain_once(payload=None):
    payload = payload or {}
    confirm_error = require_real_confirmation(payload)
    if confirm_error:
        return confirm_error
    steps = []
    steps.append({"name": "系统自检", "result": py_run_system_self_check()})
    steps.append({"name": "真实日报", "result": py_run_report_once(payload)})
    steps.append({"name": "真实预警", "result": py_run_alert_check_once(payload)})
    steps.append({"name": "真实智能上素材", "result": py_run_smart_material_once(payload)})
    steps.append({"name": "真实不过审检测", "result": py_check_material_review_once(payload)})
    steps.append({"name": "真实低消耗清理", "result": py_run_material_cleanup_once(payload)})
    passed = all(step["result"].get("ok") for step in steps)
    return ok({"passed": passed, "steps": steps}) if passed else fail("全链路验收未通过，请查看失败步骤", "FULL_CHAIN_FAILED", {"steps": steps})


@eel.expose
@api_guard
def py_export_diagnostic_report():
    return ok(export_diagnostic_report({"app_status": py_get_app_status().get("data", {})}), "诊断报告已导出")


def close_previous_app_instance(port: int = 8765) -> None:
    if not sys.platform.startswith("win"):
        return
    current_pid = os.getpid()
    current_exe = Path(sys.executable).name.lower()
    try:
        pids = set()
        try:
            import psutil  # type: ignore

            for conn in psutil.net_connections(kind="tcp"):
                local = getattr(conn, "laddr", None)
                local_port = getattr(local, "port", None)
                if local_port == port and conn.pid and int(conn.pid) != current_pid:
                    pids.add(int(conn.pid))
        except Exception:
            pids = set()

        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for line in (result.stdout or "").splitlines():
            parts = line.split()
            if len(parts) < 5:
                continue
            local_addr = parts[1]
            state = parts[3].upper()
            pid_text = parts[-1]
            if not local_addr.endswith(f":{port}") or state != "LISTENING":
                continue
            if pid_text.isdigit() and int(pid_text) != current_pid:
                pids.add(int(pid_text))
        for pid in pids:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        legacy_names = [
            "贸神智控台.exe",
            "千川飞书智能素材工具.exe",
            "千川投放自动化助手.exe",
            "qianchuan_feishu_smart_material_app.exe",
        ]
        killed_legacy = []
        for exe_name in legacy_names:
            if exe_name.lower() == current_exe:
                continue
            result = subprocess.run(
                ["taskkill", "/IM", exe_name, "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode == 0:
                killed_legacy.append(exe_name)
        if pids:
            log_info(f"已关闭旧系统实例: {sorted(pids)}")
        if killed_legacy:
            log_info(f"已关闭旧版进程: {', '.join(killed_legacy)}")
        if not pids and not killed_legacy:
            log_info(f"未发现占用端口 {port} 的旧系统实例")
    except Exception as exc:
        log_error(f"关闭旧系统实例失败: {exc}")

def main():
    close_previous_app_instance()
    state = read_json("app_state.json", {})
    state["last_started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    write_json("app_state.json", state)
    log_info("智贸千川控制台启动成功")
    eel.init(str(ROOT_DIR / "web"))
    eel.start("index.html", mode="chrome", host="127.0.0.1", port=8765, size=(1320, 860), cmdline_args=["--app-name=智贸千川控制台"])


if __name__ == "__main__":
    main()
