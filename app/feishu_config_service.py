from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from .config_store import read_json, write_json


APP_NAME = "\u667a\u8d38\u5343\u5ddd\u63a7\u5236\u53f0"
SENSITIVE_KEYS = {"app_secret", "encrypt_key", "verification_token", "webhook_url"}


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def blank_config() -> dict:
    return {
        "app": {
            "app_id": "",
            "app_secret": "",
            "encrypt_key": "",
            "verification_token": "",
            "bot_name": APP_NAME,
        },
        "setup_checklist": {
            "bot_enabled": False,
            "message_send_permission_enabled": False,
            "message_receive_event_enabled": False,
            "long_connection_selected": False,
            "message_receive_event_subscribed": False,
            "bot_added_to_group": False,
            "app_info_saved": False,
        },
        "event_receive": {
            "enabled": True,
            "mode": "long_connection",
            "auto_reconnect": True,
            "subscribed_events": ["im.message.receive_v1"],
        },
        "message_targets": [],
        "default_report_target_ids": [],
        "default_alert_target_ids": [],
        "default_material_target_ids": [],
        "default_system_target_ids": [],
        "legacy_webhooks": [],
    }


def mask_value(value: str) -> str:
    value = str(value or "")
    if not value:
        return ""
    if len(value) <= 8:
        return value[:2] + "****"
    return value[:4] + "****" + value[-4:]


def valid_receive_id(receive_id_type: str, receive_id: str) -> bool:
    value = str(receive_id or "").strip()
    if not value:
        return False
    if receive_id_type == "webhook":
        return value.startswith("http://") or value.startswith("https://")
    if receive_id_type == "chat_id":
        return value.startswith("oc_") and len(value) >= 16
    if receive_id_type == "open_id":
        return value.startswith("ou_") and len(value) >= 16
    if receive_id_type == "email":
        return "@" in value and "." in value
    return len(value) >= 8


def _merge_dict(base: dict, incoming: dict) -> dict:
    result = deepcopy(base)
    for key, value in (incoming or {}).items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _merge_dict(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


class FeishuConfigService:
    def get_config(self) -> dict:
        raw = read_json("feishu_config.json", {})
        config = self.normalize_config(raw)
        if config != raw:
            write_json("feishu_config.json", config)
        return config

    def save_config(self, incoming: dict) -> dict:
        current = self.get_config()
        merged = _merge_dict(current, incoming or {})
        config = self.normalize_config(merged, current=current)
        write_json("feishu_config.json", config)
        return config

    def masked_config(self) -> dict:
        return self.mask_config(self.get_config())

    def validate_app_info(self) -> dict:
        app = self.get_config().get("app") or {}
        missing = [key for key in ("app_id", "app_secret") if not app.get(key)]
        return {
            "ok": not missing,
            "missing": missing,
            "message": "" if not missing else "App ID / App Secret 还未填写",
        }

    def normalize_config(self, raw: dict, current: dict | None = None) -> dict:
        raw = raw if isinstance(raw, dict) else {}
        current = current or {}
        config = blank_config()

        app = raw.get("app") if isinstance(raw.get("app"), dict) else {}
        legacy_app = {
            "app_id": raw.get("app_id", ""),
            "app_secret": raw.get("app_secret", ""),
            "encrypt_key": raw.get("encrypt_key", ""),
            "verification_token": raw.get("verification_token", ""),
            "bot_name": raw.get("bot_name", ""),
        }
        config["app"].update({k: v for k, v in legacy_app.items() if v})
        config["app"].update({k: v for k, v in app.items() if v is not None})
        if not config["app"].get("bot_name"):
            config["app"]["bot_name"] = APP_NAME

        checklist = raw.get("setup_checklist") if isinstance(raw.get("setup_checklist"), dict) else {}
        config["setup_checklist"].update(checklist)
        config["setup_checklist"]["app_info_saved"] = bool(
            config["setup_checklist"].get("app_info_saved")
            or (config["app"].get("app_id") and config["app"].get("app_secret"))
        )

        event_cfg = raw.get("event_receive") if isinstance(raw.get("event_receive"), dict) else {}
        config["event_receive"].update(event_cfg)
        config["event_receive"]["mode"] = "long_connection"
        config["event_receive"].setdefault("subscribed_events", ["im.message.receive_v1"])

        raw_targets = raw.get("message_targets")
        if raw_targets is None:
            raw_targets = raw.get("targets") or []
        old_targets = {}
        for item in (current.get("message_targets") or []):
            if isinstance(item, dict) and item.get("id"):
                old_targets[item["id"]] = item
        config["message_targets"] = [self.normalize_target(item, old_targets) for item in raw_targets or [] if isinstance(item, dict)]

        for key in (
            "default_report_target_ids",
            "default_alert_target_ids",
            "default_material_target_ids",
            "default_system_target_ids",
        ):
            config[key] = list(raw.get(key) or [])

        legacy_defaults = list(raw.get("default_target_ids") or [])
        if legacy_defaults:
            if not config["default_report_target_ids"]:
                config["default_report_target_ids"] = legacy_defaults
            if not config["default_alert_target_ids"]:
                config["default_alert_target_ids"] = legacy_defaults
            if not config["default_system_target_ids"]:
                config["default_system_target_ids"] = legacy_defaults

        config["legacy_webhooks"] = list(raw.get("legacy_webhooks") or [])

        # Compatibility aliases for old modules and old frontend code.
        config["app_id"] = config["app"].get("app_id", "")
        config["app_secret"] = config["app"].get("app_secret", "")
        config["encrypt_key"] = config["app"].get("encrypt_key", "")
        config["verification_token"] = config["app"].get("verification_token", "")
        config["bot_name"] = config["app"].get("bot_name", APP_NAME)
        config["targets"] = config["message_targets"]
        config["default_target_ids"] = config["default_report_target_ids"]
        return config

    def normalize_target(self, item: dict, old_targets: dict | None = None) -> dict:
        old_targets = old_targets or {}
        target_id = item.get("id") or f"target_{uuid4().hex[:10]}"
        old = old_targets.get(target_id, {})
        receive_id_type = item.get("receive_id_type") or item.get("type") or old.get("receive_id_type") or old.get("type") or "chat_id"
        if receive_id_type == "webhook":
            receive_id = item.get("receive_id") or item.get("webhook_url") or old.get("receive_id") or old.get("webhook_url") or ""
        elif receive_id_type == "chat_id":
            receive_id = item.get("receive_id") or item.get("chat_id") or old.get("receive_id") or old.get("chat_id") or ""
        elif receive_id_type in {"open_id", "user_id", "email"}:
            receive_id = item.get("receive_id") or item.get(receive_id_type) or old.get("receive_id") or old.get(receive_id_type) or ""
        else:
            receive_id = item.get("receive_id") or old.get("receive_id") or ""
        usage = item.get("usage")
        if not isinstance(usage, list):
            usage = old.get("usage") if isinstance(old.get("usage"), list) else ["report", "alert", "material", "system"]
        created_at = item.get("created_at") or old.get("created_at") or now_str()
        enabled = bool(item.get("enabled", old.get("enabled", True))) and valid_receive_id(receive_id_type, receive_id)
        target = {
            "id": target_id,
            "name": item.get("name") or old.get("name") or "飞书消息目标",
            "receive_id_type": receive_id_type,
            "receive_id": receive_id,
            "usage": usage,
            "enabled": enabled,
            "created_at": created_at,
            "updated_at": now_str(),
        }
        if receive_id and not valid_receive_id(receive_id_type, receive_id):
            target["disabled_reason"] = "飞书 ID 无效，请启动长连接后从最近消息一键保存"
        target["type"] = receive_id_type
        target["webhook_url"] = item.get("webhook_url") or (receive_id if receive_id_type == "webhook" else old.get("webhook_url", ""))
        target["chat_id"] = item.get("chat_id") or (receive_id if receive_id_type == "chat_id" else old.get("chat_id", ""))
        target["open_id"] = item.get("open_id") or (receive_id if receive_id_type == "open_id" else old.get("open_id", ""))
        target["user_id"] = item.get("user_id") or (receive_id if receive_id_type == "user_id" else old.get("user_id", ""))
        target["email"] = item.get("email") or (receive_id if receive_id_type == "email" else old.get("email", ""))
        return target

    def mask_config(self, value):
        if isinstance(value, dict):
            masked = {}
            for key, item in value.items():
                masked[key] = mask_value(item) if key in SENSITIVE_KEYS else self.mask_config(item)
            return masked
        if isinstance(value, list):
            return [self.mask_config(item) for item in value]
        return value
