from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime

from .config_store import append_record, fail, ok, read_json, write_json
from .feishu_event_handlers import handle_message_receive
from .logger import log_error, log_info


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class FeishuEventService:
    def __init__(self, feishu_service, message_service, action_handler):
        self.feishu_service = feishu_service
        self.message_service = message_service
        self.action_handler = action_handler
        self._thread: threading.Thread | None = None
        self._stop_requested = False
        self._client = None
        self._status = {
            "enabled": True,
            "mode": "long_connection",
            "status": "stopped",
            "connected": False,
            "last_connected_at": "",
            "last_event_at": "",
            "last_message_id": "",
            "last_chat_id": "",
            "last_sender_open_id": "",
            "last_error": "",
            "reconnect_count": 0,
        }

    def start(self) -> dict:
        config = self.feishu_service.get_config()
        event_cfg = config.get("event_receive") or {}
        if not event_cfg.get("enabled", True):
            self._status.update({"enabled": False, "status": "stopped", "connected": False, "last_error": "长连接事件接收未启用"})
            return fail("飞书长连接事件接收未启用", "FEISHU_EVENT_DISABLED", self.status())
        app = config.get("app") or {}
        if not app.get("app_id") or not app.get("app_secret"):
            self._status.update({"enabled": True, "status": "failed", "connected": False, "last_error": "App ID / App Secret 未填写"})
            return fail("飞书 App ID / App Secret 未填写，无法启动长连接", "FEISHU_APP_CREDENTIALS_REQUIRED", self.status())
        if self._thread and self._thread.is_alive():
            return ok(self.status(), "飞书长连接已在运行")

        self._stop_requested = False
        self._status.update({"enabled": True, "status": "starting", "connected": False, "last_error": ""})
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()

        deadline = time.time() + 3
        while time.time() < deadline:
            status = self.status()
            if status.get("status") != "starting":
                return ok(status, "飞书长连接已启动" if status.get("connected") else "飞书长连接启动失败")
            time.sleep(0.1)
        return ok(self.status(), "飞书长连接正在启动，请稍后刷新状态")

    def stop(self) -> dict:
        self._stop_requested = True
        self._status.update({"status": "stopping", "connected": False})
        client = self._client
        if client is not None:
            try:
                setattr(client, "_auto_reconnect", False)
                disconnect = getattr(client, "_disconnect", None)
                if disconnect:
                    result = disconnect()
                    if asyncio.iscoroutine(result):
                        asyncio.run(result)
            except Exception as exc:
                self._status["last_error"] = str(exc)
                log_error(f"停止飞书长连接失败: {exc}")
        self._status.update({"status": "stopped", "connected": False})
        return ok(self.status(), "飞书长连接已停止")

    def status(self) -> dict:
        data = dict(self._status)
        data["thread_alive"] = bool(self._thread and self._thread.is_alive())
        return data

    def list_runs(self, limit: int = 100) -> list[dict]:
        rows = read_json("feishu_event_runs.json", [])
        return rows[: max(1, min(int(limit or 100), 500))] if isinstance(rows, list) else []

    def clear_runs(self) -> None:
        write_json("feishu_event_runs.json", [])
        self._status.update({"last_event_at": "", "last_message_id": "", "last_chat_id": "", "last_sender_open_id": ""})

    def _thread_main(self) -> None:
        while not self._stop_requested:
            try:
                self._status.update({"status": "starting", "connected": False, "last_error": ""})
                self._connect_once()
                break
            except Exception as exc:
                self._status.update({"status": "failed", "connected": False, "last_error": str(exc)})
                log_error(f"飞书长连接异常: {exc}")
                config = self.feishu_service.get_config()
                auto_reconnect = (config.get("event_receive") or {}).get("auto_reconnect", True)
                if not auto_reconnect or self._stop_requested:
                    break
                self._status["reconnect_count"] = int(self._status.get("reconnect_count") or 0) + 1
                time.sleep(5)

    def _connect_once(self) -> None:
        config = self.feishu_service.get_config()
        app = config.get("app") or {}
        try:
            import lark_oapi as lark
        except Exception as exc:
            raise RuntimeError(f"飞书 SDK 不可用: {exc}") from exc

        handler = (
            lark.EventDispatcherHandler.builder(app.get("encrypt_key") or "", app.get("verification_token") or "")
            .register_p2_im_message_receive_v1(self._on_message)
            .build()
        )
        client = lark.ws.Client(
            app.get("app_id"),
            app.get("app_secret"),
            event_handler=handler,
            auto_reconnect=bool((config.get("event_receive") or {}).get("auto_reconnect", True)),
        )
        self._client = client
        self._status.update({"status": "running", "connected": True, "last_connected_at": now_str(), "last_error": ""})
        log_info("飞书长连接已进入监听，等待 im.message.receive_v1 事件")
        client.start()
        if not self._stop_requested:
            self._status.update({"status": "stopped", "connected": False})
            log_info("飞书长连接监听已退出")

    def _on_message(self, data) -> None:
        info = handle_message_receive(data)
        reply_text = self.action_handler(info.get("action"), info)
        reply_result = self.message_service.reply_message(info.get("message_id", ""), "text", reply_text)
        reply_sent = bool(reply_result.get("ok"))
        error = "" if reply_sent else (reply_result.get("message") or reply_result.get("error") or "")
        record = {
            "event_id": info.get("event_id", ""),
            "event_type": "im.message.receive_v1",
            "message_id": info.get("message_id", ""),
            "chat_id": info.get("chat_id", ""),
            "sender_id": info.get("sender_id", ""),
            "sender_open_id": info.get("sender_open_id", ""),
            "sender_user_id": info.get("sender_user_id", ""),
            "sender_union_id": info.get("sender_union_id", ""),
            "message_type": info.get("message_type", ""),
            "text": info.get("text", ""),
            "handler_action": info.get("action", ""),
            "reply_sent": reply_sent,
            "reply_message": reply_text,
            "created_at": now_str(),
            "error": error,
        }
        append_record("feishu_event_runs.json", record)
        self._status.update(
            {
                "status": "running",
                "connected": True,
                "last_event_at": record["created_at"],
                "last_message_id": record["message_id"],
                "last_chat_id": record["chat_id"],
                "last_sender_open_id": record["sender_open_id"],
                "last_error": error,
            }
        )
        if reply_sent:
            log_info(f"飞书收到消息并已回复: {info.get('action')} {info.get('text')}")
        else:
            log_error(f"飞书收到消息但回复失败: {error}")
