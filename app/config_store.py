from __future__ import annotations

import json
import os
from datetime import datetime
from copy import deepcopy
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT_DIR / "data"
LOG_DIR = ROOT_DIR / "logs"
BROWSER_PROFILE_DIR = DATA_DIR / "browser_profiles"


DEFAULTS: dict[str, Any] = {
    "accounts.json": [],
    "feishu_config.json": {
        "app_id": "",
        "app_secret": "",
        "encrypt_key": "",
        "verification_token": "",
        "bot_name": "智贸千川控制台",
        "message_targets": [],
        "default_report_target_ids": [],
        "default_alert_target_ids": [],
        "event_receive": {
            "enabled": False,
            "mode": "long_connection",
            "auto_reconnect": True,
            "subscribed_events": ["im.message.receive_v1"],
        },
        "targets": [],
        "default_target_ids": [],
    },
    "report_config.json": {
        "enabled": False,
        "report_time": "09:30",
        "timezone": "Asia/Shanghai",
        "account_uuids": [],
        "feishu_target_ids": [],
        "sections": {
            "account_yesterday": True,
            "account_7d": True,
            "account_30d": True,
            "plan_detail": True,
            "material_top": True,
            "warnings": True,
        },
        "fields": {
            "account": ["cost", "roi", "gmv", "orders", "clicks", "ctr", "cvr"],
            "plan": ["plan_name", "delivery_mode", "cost", "roi", "gmv", "status"],
            "material": [
                "material_name",
                "cost",
                "roi",
                "plan_name",
                "editor",
                "operator",
                "mix_id",
            ],
        },
        "plan_detail_limit": 50,
        "material_top_limit": 20,
        "send_empty_report": False,
        "last_sent_date": "",
    },
    "alert_config.json": {
        "enabled": False,
        "check_interval_minutes": 10,
        "account_uuids": [],
        "feishu_target_ids": [],
        "rules": [
            {
                "id": "rule_fast_spend",
                "enabled": True,
                "name": "计划消耗过快",
                "scope": "plan",
                "metric": "cost_current_hour",
                "operator": ">=",
                "threshold": 500,
                "extra_conditions": [
                    {
                        "metric": "roi_current_hour",
                        "operator": "<",
                        "threshold": 1.2,
                    }
                ],
                "min_cost": 0,
                "cooldown_minutes": 60,
                "severity": "warning",
            },
            {
                "id": "rule_low_roi",
                "enabled": True,
                "name": "ROI 异常偏低",
                "scope": "plan",
                "metric": "roi_today",
                "operator": "<",
                "threshold": 1.0,
                "min_cost": 100,
                "cooldown_minutes": 60,
                "severity": "danger",
            },
        ],
        "cooldowns": [],
        "last_checked_at": "",
    },
    "smart_material_config.json": {
        "enabled": False,
        "account_uuid": "",
        "plan_scope": {"mode": "selected", "plan_ids": []},
        "upload_scope": {"mode": "selected", "plan_ids": [], "product_link_keys": [], "product_ids": []},
        "delivery_types": {
            "live_plan": True,
            "product_plan": True,
            "single_product_plan": True,
            "multi_product_plan": True,
        },
        "material_folder": "",
        "strategy": {
            "mode": "ratio_smart_mix",
            "old_material_ratio": 0.2,
            "hot_material_ratio": 0.3,
            "new_material_ratio": 0.5,
            "batch_size": 20,
            "add_interval_minutes": 60,
            "review_check_interval_minutes": 10,
            "min_editor_coverage": True,
            "weekly_spend_weight_enabled": True,
            "date_range": "today",
            "date_start": "",
            "date_end": "",
            "date_order": "desc",
            "material_date_mode": "platform_created_time",
            "name_parse_filter_enabled": False,
        },
        "automation": {
            "mode": "manual_only",
            "scheduled_at": "",
            "run_immediately_on_start": True,
            "last_run_at": "",
            "last_run_status": "",
            "completed_at": "",
        },
        "replacement": {
            "enabled": True,
            "delete_old_failed_only": True,
            "replace_new_failed_same_clip_same_date": True,
            "notify_when_no_replacement": True,
        },
        "link_tag_upload_enabled": False,
        "cleanup": {
            "cleanup_enabled": True,
            "min_age_days": 7,
            "continuous_low_spend_days": 3,
            "low_spend_threshold": 10,
            "cleanup_interval_hours": 24,
            "delete_binding_only": True,
        },
        "feishu_target_ids": [],
        "last_add_at": "",
        "last_review_check_at": "",
        "last_cleanup_at": "",
    },
    "material_registry.json": [],
    "qianchuan_video_library.json": [],
    "material_config.json": {
        "material_folder": "",
        "name_parse_regex": (
            r"^(?P<material_type>[A-Za-z]{1,4})"
            r"(?P<editor>[\u4e00-\u9fa5A-Za-z])"
            r"(?P<operator>[\u4e00-\u9fa5A-Za-z])"
            r"(?P<mix_id>[A-Za-z]+\d+)"
            r"(?P<r_index>R\d+)"
            r"(?P<date_code>d\d{1,2}\.\d{1,2})"
        ),
        "tag_rules": [],
    },
    "plan_link_tag_mapping.json": [],
    "report_runs.json": [],
    "alert_runs.json": [],
    "material_runs.json": [],
    "feishu_event_runs.json": [],
    "feishu_message_log.json": [],
    "qianchuan_selectors.json": {
        "login": {
            "login_url": "https://qianchuan.jinritemai.com/",
            "logged_in_markers": [],
            "login_markers": ["text=登录", "text=扫码登录"],
            "captcha_markers": ["text=验证码", "text=安全验证", "text=风控"],
            "account_name_selectors": [],
        },
        "account": {
            "account_name_selectors": [],
            "account_id_selectors": [],
            "aavid_selectors": [],
            "shop_name_selectors": [],
            "account_menu_selectors": [],
        },
        "plans": {
            "plan_list_url": "",
            "plan_table": "",
            "plan_row": "",
            "plan_name": "",
            "plan_id": "",
            "plan_status": "",
            "plan_cost": "",
            "plan_roi": "",
        },
        "product_links": {
            "product_link_panel": "",
            "product_link_row": "",
            "product_id": "",
            "product_name": "",
            "product_url": "",
        },
        "materials": {
            "video_library_url": "https://qianchuan.jinritemai.com/tools/creative-management/video-library?aavid={aavid}",
            "material_table": "",
            "material_row": "",
            "material_name": "",
            "material_id": "",
            "review_status": "",
            "video_library_button": "",
            "video_library_panel": "",
            "video_search_input": "",
            "video_search_button": "",
            "video_result_row": "",
            "video_result_name": "",
            "video_result_id": "",
            "video_select_checkbox": "",
            "add_selected_button": "",
            "upload_button": "",
            "file_input": "",
            "confirm_button": "",
            "success_marker": "",
        },
    },
    "qianchuan_api_rules.json": {
        "account_info": {
            "url_keywords": ["qianchuan", "jinritemai", "advertiser", "account", "user", "shop", "profile"],
            "field_paths": {
                "account_name": [],
                "advertiser_id": [],
                "aavid": [],
                "shop_name": [],
            },
        },
        "plan_list": {
            "url_keywords": ["plan", "campaign", "ad"],
            "list_paths": [],
            "field_paths": {
                "plan_id": [],
                "plan_name": [],
                "status": [],
                "cost": [],
                "roi": [],
            },
        },
        "product_links": {
            "url_keywords": ["product", "goods", "link"],
            "list_paths": [],
            "field_paths": {
                "product_id": [],
                "product_name": [],
                "product_url": [],
            },
        },
        "material_upload": {
            "url_keywords": ["material", "creative", "video", "upload"],
            "success_markers": [],
        },
    },
    "app_state.json": {
        "scheduler_running": False,
        "today_feishu_messages": 0,
        "headless": False,
        "last_started_at": "",
    },
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    (LOG_DIR / "screenshots").mkdir(parents=True, exist_ok=True)
    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)


def default_for(filename: str) -> Any:
    return deepcopy(DEFAULTS.get(filename, {}))


def deep_merge(default: Any, current: Any) -> Any:
    if isinstance(default, dict) and isinstance(current, dict):
        merged = deepcopy(default)
        for key, value in current.items():
            merged[key] = deep_merge(default.get(key), value) if key in default else value
        return merged
    if current is None:
        return deepcopy(default)
    return current


def _migrate_qianchuan_selectors(value: Any) -> dict:
    default = default_for("qianchuan_selectors.json")
    if not isinstance(value, dict):
        return default
    if any(key in value for key in ("login", "account", "plans", "product_links", "materials")):
        return deep_merge(default, value)
    migrated = default
    migrated["plans"]["plan_list_url"] = value.get("plan_list_url", "")
    migrated["plans"]["plan_row"] = value.get("plan_rows", "")
    migrated["plans"]["plan_name"] = value.get("plan_name", "")
    migrated["product_links"]["product_link_row"] = value.get("product_link_rows", "")
    migrated["product_links"]["product_name"] = value.get("product_name", "")
    migrated["materials"]["material_row"] = value.get("plan_material_rows", "")
    migrated["materials"]["material_id"] = value.get("material_id_attr", "")
    migrated["materials"]["upload_button"] = value.get("upload_button", "")
    migrated["materials"]["file_input"] = value.get("file_input", "")
    migrated["materials"]["confirm_button"] = value.get("submit_button", "") or value.get("confirm_button", "")
    return migrated


def migrate_config(filename: str, value: Any) -> Any:
    if filename == "qianchuan_selectors.json":
        return _migrate_qianchuan_selectors(value)
    default = default_for(filename)
    if isinstance(default, dict):
        return deep_merge(default, value if isinstance(value, dict) else {})
    return value


def path_for(filename: str) -> Path:
    ensure_dirs()
    return DATA_DIR / filename


def read_json(filename: str, default: Any | None = None) -> Any:
    ensure_dirs()
    path = path_for(filename)
    if not path.exists():
        value = default_for(filename) if default is None else deepcopy(default)
        write_json(filename, value)
        return value
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        migrated = migrate_config(filename, value)
        if migrated != value:
            write_json(filename, migrated)
        return migrated
    except json.JSONDecodeError:
        backup = path.with_name(path.stem + ".broken.json")
        try:
            path.replace(backup)
        except OSError:
            pass
        value = default_for(filename) if default is None else deepcopy(default)
        write_json(filename, value)
        return value


def write_json(filename: str, data: Any) -> None:
    ensure_dirs()
    path = path_for(filename)
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def append_record(filename: str, record: dict[str, Any], max_records: int = 1000) -> list[dict[str, Any]]:
    records = read_json(filename, [])
    if not isinstance(records, list):
        records = []
    records.insert(0, record)
    records = records[:max_records]
    write_json(filename, records)
    return records


def initialize_data_files() -> None:
    ensure_dirs()
    for filename in DEFAULTS:
        if not path_for(filename).exists():
            write_json(filename, default_for(filename))
        else:
            read_json(filename)


def config_file_status() -> list[dict[str, Any]]:
    ensure_dirs()
    rows = []
    for filename in DEFAULTS:
        path = path_for(filename)
        exists = path.exists()
        stat = path.stat() if exists else None
        rows.append(
            {
                "name": filename,
                "path": str(path),
                "exists": exists,
                "size": stat.st_size if stat else 0,
                "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S") if stat else "",
            }
        )
    return rows


def ok(data: Any = None, message: str = "") -> dict[str, Any]:
    return {"ok": True, "data": {} if data is None else data, "message": message, "error": ""}


def fail(message: str, error: str = "ERROR", data: Any = None) -> dict[str, Any]:
    return {"ok": False, "data": data, "message": message, "error": error}


def real_adapter_required(message: str = "真实平台适配配置缺失，无法执行") -> dict[str, Any]:
    return fail(message, "REAL_ADAPTER_REQUIRED", {"status": "failed"})
