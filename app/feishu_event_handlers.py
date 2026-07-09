from __future__ import annotations

import json
from uuid import uuid4


def get_value(obj, path: str, default=""):
    value = obj
    for part in path.split("."):
        if value is None:
            return default
        if isinstance(value, dict):
            value = value.get(part)
        else:
            value = getattr(value, part, None)
    return default if value in (None, "") else value


def normalize_message_text(content, message_type: str = "text") -> str:
    if isinstance(content, str):
        raw = content
    elif isinstance(content, dict):
        raw = json.dumps(content, ensure_ascii=False)
    else:
        raw = str(content or "")
    if message_type != "text":
        return raw.strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return str(parsed.get("text") or parsed.get("content") or raw).strip()
    except Exception:
        pass
    return raw.strip().strip('"').strip("'")


def classify_command(text: str) -> str:
    value = (text or "").strip()
    if not value:
        return "help"
    command = (
        value.replace("@", "")
        .replace("智贸千川控制台", "")
        .replace("佳民招财猫", "")
        .strip()
    )
    exact = {
        "状态": "status",
        "日报": "report",
        "预警": "alert",
        "素材状态": "material_status",
        "运行记录": "runs",
        "启动调度": "start_scheduler",
        "停止调度": "stop_scheduler",
        "帮助": "help",
        "help": "help",
    }
    lowered = command.lower()
    if command in exact:
        return exact[command]
    if lowered in exact:
        return exact[lowered]
    if "状态" in command:
        return "material_status" if "素材" in command else "status"
    if "日报" in command:
        return "report"
    if "预警" in command:
        return "alert"
    if "素材" in command:
        return "material_status"
    if "启动" in command and "调度" in command:
        return "start_scheduler"
    if "停止" in command and "调度" in command:
        return "stop_scheduler"
    if "记录" in command:
        return "runs"
    return "help"


def handle_message_receive(event) -> dict:
    """Extract IDs from official P2ImMessageReceiveV1 or dict payload."""
    message = get_value(event, "event.message", {}) or get_value(event, "message", {}) or {}
    sender_id_obj = get_value(event, "event.sender.sender_id", {}) or get_value(event, "sender.sender_id", {}) or {}
    header = get_value(event, "header", {}) or {}
    event_id = (
        get_value(event, "event_id")
        or get_value(event, "header.event_id")
        or (header.get("event_id") if isinstance(header, dict) else "")
        or f"evt_{uuid4().hex[:12]}"
    )
    message_id = get_value(message, "message_id") or get_value(event, "event.message.message_id") or get_value(event, "message_id")
    chat_id = get_value(message, "chat_id") or get_value(event, "event.message.chat_id") or get_value(event, "chat_id")
    message_type = get_value(message, "message_type") or get_value(event, "event.message.message_type") or get_value(event, "message_type", "text")
    content = get_value(message, "content") or get_value(event, "event.message.content") or get_value(event, "content")
    sender_open_id = get_value(sender_id_obj, "open_id") or get_value(event, "sender_open_id")
    sender_user_id = get_value(sender_id_obj, "user_id") or get_value(event, "sender_user_id")
    sender_union_id = get_value(sender_id_obj, "union_id") or get_value(event, "sender_union_id")
    text = normalize_message_text(content, message_type)
    return {
        "event_id": str(event_id or ""),
        "message_id": str(message_id or ""),
        "chat_id": str(chat_id or ""),
        "sender_id": str(sender_open_id or sender_user_id or sender_union_id or ""),
        "sender_open_id": str(sender_open_id or ""),
        "sender_user_id": str(sender_user_id or ""),
        "sender_union_id": str(sender_union_id or ""),
        "message_type": str(message_type or "text"),
        "text": text,
        "action": classify_command(text),
    }
