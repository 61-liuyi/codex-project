from __future__ import annotations

import json
import platform
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .config_store import DATA_DIR, LOG_DIR, ROOT_DIR, config_file_status, read_json
from .logger import mask_secret


SECRET_KEYS = {"app_secret", "encrypt_key", "verification_token", "webhook_url"}


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: (mask_secret(v) if k in SECRET_KEYS else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(x) for x in value]
    return value


def failure(error: str, message: str, data: dict | None = None) -> dict:
    return {"ok": False, "error": error, "message": message, "data": data or {}}


def selector_failure(selector_key: str, message: str, data: dict | None = None) -> dict:
    payload = {"selector_key": selector_key}
    payload.update(data or {})
    return failure("SELECTOR_NOT_FOUND", message, payload)


def export_diagnostic_report(extra: dict | None = None) -> dict:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output = LOG_DIR / f"diagnostic_report_{timestamp}.zip"
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    files = {
        "accounts.json": redact(read_json("accounts.json", [])),
        "feishu_config.json": redact(read_json("feishu_config.json", {})),
        "report_config.json": read_json("report_config.json", {}),
        "alert_config.json": read_json("alert_config.json", {}),
        "smart_material_config.json": read_json("smart_material_config.json", {}),
        "report_runs.json": read_json("report_runs.json", []),
        "alert_runs.json": read_json("alert_runs.json", []),
        "material_runs.json": read_json("material_runs.json", []),
        "feishu_event_runs.json": read_json("feishu_event_runs.json", []),
        "feishu_message_log.json": redact(read_json("feishu_message_log.json", [])),
        "qianchuan_selectors.json": read_json("qianchuan_selectors.json", {}),
        "config_file_status.json": config_file_status(),
        "system_self_check.json": {
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "root_dir": str(ROOT_DIR),
            **(extra or {}),
        },
    }

    registry = read_json("material_registry.json", [])
    files["material_registry_summary.json"] = {
        "count": len(registry) if isinstance(registry, list) else 0,
        "sample": registry[:5] if isinstance(registry, list) else [],
    }

    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as zf:
        app_log = LOG_DIR / "app.log"
        if app_log.exists():
            zf.write(app_log, "app.log")
        screenshot_dir = LOG_DIR / "screenshots"
        if screenshot_dir.exists():
            for item in sorted(screenshot_dir.glob("*"))[-20:]:
                if item.is_file():
                    zf.write(item, f"screenshots/{item.name}")
        for name, content in files.items():
            zf.writestr(name, json.dumps(content, ensure_ascii=False, indent=2))

    return {"path": str(output), "size": output.stat().st_size}
