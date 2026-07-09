from __future__ import annotations

import re
from datetime import datetime
from uuid import uuid4

from .config_store import read_json
from .feishu_config_service import FeishuConfigService


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def looks_like_feishu_id(receive_id_type: str, receive_id: str) -> bool:
    value = str(receive_id or "").strip()
    if not value:
        return False
    if receive_id_type == "email":
        return "@" in value and "." in value
    if receive_id_type == "webhook":
        return value.startswith("http://") or value.startswith("https://")
    if receive_id_type == "chat_id":
        return value.startswith("oc_") and len(value) >= 16
    if receive_id_type == "open_id":
        return value.startswith("ou_") and len(value) >= 16
    if receive_id_type == "user_id":
        return bool(re.match(r"^[A-Za-z0-9_-]{8,}$", value))
    return bool(re.match(r"^[A-Za-z0-9_-]{8,}$", value))


class FeishuIdHelper:
    def __init__(self, config_service: FeishuConfigService | None = None):
        self.config_service = config_service or FeishuConfigService()

    def recent_ids(self, limit: int = 20) -> dict:
        rows = read_json("feishu_event_runs.json", [])
        rows = rows if isinstance(rows, list) else []
        latest = rows[0] if rows else {}
        return {
            "latest": latest,
            "events": rows[: max(1, min(int(limit or 20), 100))],
            "last_message_id": latest.get("message_id", ""),
            "last_chat_id": latest.get("chat_id", ""),
            "last_sender_open_id": latest.get("sender_open_id") or latest.get("sender_id", ""),
            "last_sender_user_id": latest.get("sender_user_id", ""),
            "last_text": latest.get("text", ""),
            "last_event_at": latest.get("created_at", ""),
        }

    def save_recent_id_as_target(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        ids = self.recent_ids()
        kind = payload.get("kind") or "chat"
        usage = payload.get("usage") or ["report", "alert", "material", "system"]
        if isinstance(usage, str):
            usage = [usage]

        if kind in {"chat", "group", "chat_id"}:
            receive_id_type = "chat_id"
            receive_id = payload.get("receive_id") or ids.get("last_chat_id")
            default_name = "运营群"
        elif kind in {"user", "open_id", "admin"}:
            receive_id_type = "open_id"
            receive_id = payload.get("receive_id") or ids.get("last_sender_open_id")
            default_name = "管理员"
        elif kind == "material_owner":
            receive_id_type = "open_id"
            receive_id = payload.get("receive_id") or ids.get("last_sender_open_id")
            default_name = "素材负责人"
        else:
            receive_id_type = payload.get("receive_id_type") or "chat_id"
            receive_id = payload.get("receive_id") or ""
            default_name = "飞书消息目标"

        if not ids.get("last_event_at") and not payload.get("receive_id"):
            return {
                "ok": False,
                "message": "还没有收到可保存的飞书消息，请先启动长连接，并在飞书里给机器人发送“帮助”。",
                "error": "RECENT_FEISHU_ID_REQUIRED",
                "data": ids,
            }
        if not looks_like_feishu_id(receive_id_type, receive_id):
            return {
                "ok": False,
                "message": f"当前 {receive_id_type} 不是有效飞书 ID，不能保存为主动消息目标。",
                "error": "INVALID_FEISHU_RECEIVE_ID",
                "data": {"receive_id_type": receive_id_type, "receive_id": receive_id, "recent": ids},
            }

        config = self.config_service.get_config()
        targets = config.get("message_targets") or []
        target_id = payload.get("target_id") or f"target_{uuid4().hex[:10]}"
        target = {
            "id": target_id,
            "name": payload.get("name") or default_name,
            "receive_id_type": receive_id_type,
            "receive_id": receive_id,
            "usage": usage,
            "enabled": True,
            "created_at": now_str(),
            "updated_at": now_str(),
        }
        target["type"] = receive_id_type
        if receive_id_type == "chat_id":
            target["chat_id"] = receive_id
        if receive_id_type == "open_id":
            target["open_id"] = receive_id
        targets = [x for x in targets if x.get("id") != target_id]
        targets.append(target)
        config["message_targets"] = targets

        if "report" in usage and target_id not in config.get("default_report_target_ids", []):
            config.setdefault("default_report_target_ids", []).append(target_id)
        if "alert" in usage and target_id not in config.get("default_alert_target_ids", []):
            config.setdefault("default_alert_target_ids", []).append(target_id)
        if "material" in usage and target_id not in config.get("default_material_target_ids", []):
            config.setdefault("default_material_target_ids", []).append(target_id)
        if "system" in usage and target_id not in config.get("default_system_target_ids", []):
            config.setdefault("default_system_target_ids", []).append(target_id)

        saved = self.config_service.save_config(config)
        return {"ok": True, "data": {"target": target, "config": saved}, "message": f"已保存 {target['name']} 为飞书主动消息目标", "error": ""}
