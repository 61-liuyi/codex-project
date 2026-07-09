from __future__ import annotations

from .config_store import append_record, read_json


def append_upload_run(record: dict) -> dict:
    append_record("material_runs.json", record)
    return record


def list_upload_runs(limit: int = 100) -> list[dict]:
    rows = read_json("material_runs.json", [])
    rows = [x for x in rows if x.get("type") in {"upload_material", "smart_material"}]
    return rows[: max(1, min(int(limit or 100), 500))]
