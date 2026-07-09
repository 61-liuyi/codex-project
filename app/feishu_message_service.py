from __future__ import annotations

import json
import urllib.request
from datetime import datetime
from uuid import uuid4

from .config_store import append_record, fail, ok, read_json, write_json
from .feishu_config_service import FeishuConfigService, APP_NAME, mask_value
from .logger import log_error, log_info, log_warning


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def text_content(content: str | dict) -> str:
    if isinstance(content, dict):
        return json.dumps(content, ensure_ascii=False)
    return json.dumps({"text": str(content or "")}, ensure_ascii=False)


def preview(value: str, size: int = 160) -> str:
    value = str(value or "").replace("\n", " ")
    return value[:size] + ("..." if len(value) > size else "")


class FeishuMessageService:
    def __init__(self, config_service: FeishuConfigService | None = None):
        self.config_service = config_service or FeishuConfigService()

    def send_message(self, receive_id_type: str, receive_id: str, msg_type: str = "text", content: str | dict = "", usage: str = "", target_id: str = "") -> dict:
        """message/create: active notification, does not need message_id."""
        receive_id_type = str(receive_id_type or "").strip()
        receive_id = str(receive_id or "").strip()
        msg_type = str(msg_type or "text").strip() or "text"
        if not receive_id_type or not receive_id:
            result = fail("主动发送需要 receive_id_type 和 receive_id", "FEISHU_RECEIVE_ID_REQUIRED")
            self._record("create", receive_id_type, receive_id, "", msg_type, content, result, usage, target_id)
            return result
        if receive_id_type == "webhook":
            result = self.send_webhook(receive_id, content)
            self._record("webhook", receive_id_type, receive_id, "", msg_type, content, result, usage, target_id)
            return result

        app = self.config_service.get_config().get("app") or {}
        if not app.get("app_id") or not app.get("app_secret"):
            result = fail("App ID / App Secret 未填写，无法调用 message/create", "FEISHU_APP_CREDENTIALS_REQUIRED")
            self._record("create", receive_id_type, receive_id, "", msg_type, content, result, usage, target_id)
            return result

        try:
            import lark_oapi as lark
            from lark_oapi.api.im.v1 import CreateMessageRequest, CreateMessageRequestBody
        except Exception as exc:
            result = fail(f"飞书 SDK 不可用: {exc}", "FEISHU_SDK_NOT_AVAILABLE")
            self._record("create", receive_id_type, receive_id, "", msg_type, content, result, usage, target_id)
            return result

        try:
            client = lark.Client.builder().app_id(app["app_id"]).app_secret(app["app_secret"]).build()
            request = (
                CreateMessageRequest.builder()
                .receive_id_type(receive_id_type)
                .request_body(
                    CreateMessageRequestBody.builder()
                    .receive_id(receive_id)
                    .msg_type(msg_type)
                    .content(text_content(content) if msg_type == "text" else str(content or ""))
                    .build()
                )
                .build()
            )
            response = client.im.v1.message.create(request)
            if not response.success():
                result = fail(response.msg or "飞书 message/create 调用失败", "FEISHU_MESSAGE_CREATE_FAILED", {"code": response.code})
            else:
                data = json.loads(lark.JSON.marshal(response.data) or "{}")
                result = ok(data, "message/create 主动发送成功")
                self._increment_today_count()
                log_info(f"飞书 message/create 主动发送成功: {receive_id_type} {mask_value(receive_id)}")
        except Exception as exc:
            log_error(f"飞书 message/create 异常: {exc}")
            result = fail(str(exc), "FEISHU_MESSAGE_CREATE_FAILED")

        self._record("create", receive_id_type, receive_id, "", msg_type, content, result, usage, target_id)
        return result

    def reply_message(self, message_id: str, msg_type: str = "text", content: str | dict = "") -> dict:
        """message/reply: reply to a received message event, requires message_id."""
        message_id = str(message_id or "").strip()
        msg_type = str(msg_type or "text").strip() or "text"
        if not message_id:
            result = fail("回复消息接口需要 message_id，只能用于回复收到的飞书消息事件", "MESSAGE_ID_REQUIRED")
            self._record("reply", "", "", "", msg_type, content, result)
            return result

        app = self.config_service.get_config().get("app") or {}
        if not app.get("app_id") or not app.get("app_secret"):
            result = fail("App ID / App Secret 未填写，无法调用 message/reply", "FEISHU_APP_CREDENTIALS_REQUIRED")
            self._record("reply", "", "", message_id, msg_type, content, result)
            return result

        try:
            import lark_oapi as lark
            from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody
        except Exception as exc:
            result = fail(f"飞书 SDK 不可用: {exc}", "FEISHU_SDK_NOT_AVAILABLE")
            self._record("reply", "", "", message_id, msg_type, content, result)
            return result

        try:
            client = lark.Client.builder().app_id(app["app_id"]).app_secret(app["app_secret"]).build()
            request = (
                ReplyMessageRequest.builder()
                .message_id(message_id)
                .request_body(
                    ReplyMessageRequestBody.builder()
                    .msg_type(msg_type)
                    .content(text_content(content) if msg_type == "text" else str(content or ""))
                    .build()
                )
                .build()
            )
            response = client.im.v1.message.reply(request)
            if not response.success():
                result = fail(response.msg or "飞书 message/reply 调用失败", "FEISHU_MESSAGE_REPLY_FAILED", {"code": response.code})
            else:
                data = json.loads(lark.JSON.marshal(response.data) or "{}")
                result = ok(data, "message/reply 回复成功")
                log_info(f"飞书 message/reply 回复成功: {mask_value(message_id)}")
        except Exception as exc:
            log_error(f"飞书 message/reply 异常: {exc}")
            result = fail(str(exc), "FEISHU_MESSAGE_REPLY_FAILED")

        self._record("reply", "", "", message_id, msg_type, content, result)
        return result

    def send_webhook(self, webhook_url: str, content: str | dict) -> dict:
        url = str(webhook_url or "").strip()
        if not url:
            return fail("webhook 地址为空", "WEBHOOK_EMPTY")
        text = content.get("text", "") if isinstance(content, dict) else str(content or "")
        payload = {"msg_type": "text", "content": {"text": text}}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            self._increment_today_count()
            log_info(f"飞书 webhook 发送成功: {mask_value(url)}")
            return ok({"response": body}, "webhook 主动发送成功")
        except Exception as exc:
            log_warning(f"飞书 webhook 发送失败: {mask_value(url)} {exc}")
            return fail(str(exc), "FEISHU_WEBHOOK_SEND_FAILED")

    def send_text_to_chat(self, chat_id: str, text: str) -> dict:
        return self.send_message("chat_id", chat_id, "text", text)

    def send_text_to_user(self, open_id: str, text: str) -> dict:
        return self.send_message("open_id", open_id, "text", text)

    def send_text_to_email(self, email: str, text: str) -> dict:
        return self.send_message("email", email, "text", text)

    def send_report_message(self, target_ids: list[str] | None, report_text: str) -> dict:
        return self._send_to_targets("report", target_ids, report_text)

    def send_alert_message(self, target_ids: list[str] | None, alert_text: str) -> dict:
        return self._send_to_targets("alert", target_ids, alert_text)

    def send_material_notice(self, target_ids: list[str] | None, notice_text: str) -> dict:
        return self._send_to_targets("material", target_ids, notice_text)

    def send_system_notice(self, target_ids: list[str] | None, notice_text: str) -> dict:
        return self._send_to_targets("system", target_ids, notice_text)

    def send_target(self, target: dict, text: str, usage: str = "") -> dict:
        target = self.config_service.normalize_target(target or {})
        rid_type = target.get("receive_id_type") or "chat_id"
        rid = target.get("receive_id") or target.get("webhook_url") or ""
        return self.send_message(rid_type, rid, "text", text, usage=usage, target_id=target.get("id", ""))

    def _send_to_targets(self, usage: str, target_ids: list[str] | None, text: str) -> dict:
        targets = self.resolve_targets(target_ids, usage)
        if not targets:
            return fail(f"没有可用的飞书{usage}发送目标", "FEISHU_TARGET_REQUIRED")
        results = [self.send_target(target, text, usage=usage) for target in targets]
        return ok({"results": results, "success": sum(1 for r in results if r.get("ok")), "total": len(results)}, "飞书主动通知执行完成")

    def resolve_targets(self, target_ids: list[str] | None = None, purpose: str = "default") -> list[dict]:
        config = self.config_service.get_config()
        targets = [x for x in (config.get("message_targets") or []) if x.get("enabled")]
        if target_ids is None:
            key = {
                "report": "default_report_target_ids",
                "alert": "default_alert_target_ids",
                "material": "default_material_target_ids",
                "system": "default_system_target_ids",
            }.get(purpose, "default_report_target_ids")
            target_ids = config.get(key) or []
        if target_ids:
            wanted = set(target_ids)
            return [target for target in targets if target.get("id") in wanted]
        if purpose in {"report", "alert", "material", "system"}:
            usage_targets = [target for target in targets if purpose in (target.get("usage") or [])]
            return usage_targets or targets
        return targets

    def _record(self, mode: str, receive_id_type: str, receive_id: str, message_id: str, msg_type: str, content: str | dict, result: dict, usage: str = "", target_id: str = "") -> None:
        append_record(
            "feishu_message_log.json",
            {
                "id": f"fmsg_{uuid4().hex[:12]}",
                "mode": mode,
                "usage": usage,
                "target_id": target_id,
                "receive_id_type": receive_id_type,
                "receive_id": mask_value(receive_id),
                "message_id": mask_value(message_id),
                "msg_type": msg_type,
                "content_preview": preview(content.get("text", "") if isinstance(content, dict) else str(content or "")),
                "status": "success" if result.get("ok") else "failed",
                "response": result.get("data") or {},
                "created_at": now_str(),
                "error": result.get("error") or "",
                "message": result.get("message") or "",
            },
        )

    def _increment_today_count(self) -> None:
        state = read_json("app_state.json", {})
        today = datetime.now().strftime("%Y-%m-%d")
        if state.get("feishu_count_date") != today:
            state["feishu_count_date"] = today
            state["today_feishu_messages"] = 0
        state["today_feishu_messages"] = int(state.get("today_feishu_messages") or 0) + 1
        write_json("app_state.json", state)
