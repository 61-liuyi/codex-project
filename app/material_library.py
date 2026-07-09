from __future__ import annotations

from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .config_store import read_json, write_json
from .material_name_parser import MaterialNameParser


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi"}


class MaterialLibrary:
    def __init__(self):
        self.parser = MaterialNameParser()

    def get_config(self) -> dict:
        return read_json("material_config.json", {})

    def save_config(self, config: dict) -> dict:
        base = self.get_config()
        base.update(config or {})
        write_json("material_config.json", base)
        return base

    def scan(self, payload: dict) -> dict:
        folder = Path(payload.get("folder") or payload.get("material_folder") or self.get_config().get("material_folder") or "")
        if not folder.exists() or not folder.is_dir():
            return {"ok": False, "message": "素材文件夹不存在", "items": []}
        config = self.get_config()
        items = []
        for path in folder.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in VIDEO_EXTS:
                continue
            stat = path.stat()
            parsed = self.parser.parse(path.name, config)
            items.append(
                {
                    "material_id": f"mat_{uuid4().hex[:12]}",
                    "file_path": str(path),
                    "file_name": path.name,
                    "file_ext": path.suffix.lower(),
                    "file_size": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M:%S"),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "parsed": parsed,
                    "status": "new",
                    "used_records": [],
                }
            )
        write_json("material_registry.json", items)
        config["material_folder"] = str(folder)
        write_json("material_config.json", config)
        return {"ok": True, "message": f"扫描完成，共 {len(items)} 个素材", "items": items}

    def registry(self) -> list[dict]:
        data = read_json("material_registry.json", [])
        return data if isinstance(data, list) else []

    def filter_items(self, filters: dict | None = None) -> list[dict]:
        filters = filters or {}
        items = self.registry()
        tag = filters.get("tag")
        editor = filters.get("editor")
        operator = filters.get("operator")
        date_code = filters.get("date_code")
        unused_only = bool(filters.get("unused_only"))
        result = []
        for item in items:
            parsed = item.get("parsed") or {}
            if tag and tag not in (parsed.get("tags") or []):
                continue
            if editor and parsed.get("editor") != editor:
                continue
            if operator and parsed.get("operator") != operator:
                continue
            if date_code and parsed.get("date_code") != date_code:
                continue
            if unused_only and item.get("used_records"):
                continue
            result.append(item)
        return result

    def mark_used(self, material_id: str, record: dict) -> dict | None:
        items = self.registry()
        updated = None
        for item in items:
            if item.get("material_id") == material_id:
                records = item.get("used_records")
                if not isinstance(records, list):
                    records = []
                records.append(record)
                item["used_records"] = records
                item["status"] = "used"
                updated = item
                break
        if updated:
            write_json("material_registry.json", items)
        return updated

    def already_used(self, material: dict, account_uuid: str, plan_id: str, product_id: str = "") -> bool:
        for record in material.get("used_records") or []:
            if record.get("verified_in_page") is not True:
                continue
            if (
                record.get("account_uuid") == account_uuid
                and str(record.get("plan_id") or "") == str(plan_id or "")
                and str(record.get("product_id") or "") == str(product_id or "")
            ):
                return True
        return False
