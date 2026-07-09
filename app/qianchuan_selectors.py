from __future__ import annotations

from typing import Any

from .config_store import read_json, write_json


def get_selectors() -> dict[str, Any]:
    return read_json("qianchuan_selectors.json", {})


def save_selectors(selectors: dict) -> dict:
    write_json("qianchuan_selectors.json", selectors or {})
    return get_selectors()


def section(name: str) -> dict:
    value = get_selectors().get(name) or {}
    return value if isinstance(value, dict) else {}


def first_selector(section_name: str, key: str) -> str:
    value = section(section_name).get(key)
    if isinstance(value, list):
        return next((str(x).strip() for x in value if str(x).strip()), "")
    return str(value or "").strip()


def selector_list(section_name: str, key: str) -> list[str]:
    value = section(section_name).get(key)
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    text = str(value or "").strip()
    return [text] if text else []
