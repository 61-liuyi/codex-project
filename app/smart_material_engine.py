from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

from .config_store import read_json
from .material_name_parser import MaterialNameParser


APP_NAME = "智贸千川控制台"
APPROVED_WORDS = ("正常", "审核通过", "通过", "可优化")
FAILED_WORDS = ("未过审", "审核失败", "审核不通过", "不通过", "驳回")


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def material_key(material: dict | None) -> str:
    material = material or {}
    return clean_text(
        material.get("qianchuan_material_id")
        or material.get("material_id")
        or material.get("video_id")
        or material.get("video_search_key")
        or material.get("file_name")
        or material.get("material_name")
    )


def product_id_of(value: dict | None) -> str:
    value = value or {}
    return clean_text(value.get("product_id") or value.get("id") or value.get("productId"))


def status_text(material: dict | None) -> str:
    material = material or {}
    return clean_text(
        material.get("review_status_text")
        or material.get("review_status")
        or material.get("status")
        or material.get("raw_text")
    )


def is_failed_material(material: dict | None) -> bool:
    text = status_text(material)
    return any(word in text for word in FAILED_WORDS)


def is_approved_material(material: dict | None) -> bool:
    text = status_text(material)
    if is_failed_material(material):
        return False
    return any(word in text for word in APPROVED_WORDS)


def parse_dt(value: Any) -> datetime | None:
    text = clean_text(value)
    if not text:
        return None
    if re.fullmatch(r"\d{10,13}", text):
        try:
            number = int(text)
            if len(text) == 13:
                number = number / 1000
            return datetime.fromtimestamp(number)
        except Exception:
            pass
    text = text.replace("T", " ").replace("+08:00", "")
    for fmt, size in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(text[:size], fmt)
        except Exception:
            pass
    return None


def date_code_to_iso(value: Any) -> str:
    text = clean_text(value).lower()
    m = re.fullmatch(r"d(\d{1,2})[._-](\d{1,2})", text, re.I)
    if not m:
        return ""
    month = int(m.group(1))
    day = int(m.group(2))
    try:
        return datetime(datetime.now().year, month, day).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def platform_material_date(material: dict | None) -> str:
    material = material or {}
    for key in ("created_time", "created_at", "upload_time", "modified_at", "fetched_at"):
        dt = parse_dt(material.get(key))
        if dt:
            return dt.strftime("%Y-%m-%d")
    return ""


def parsed_material_date(material: dict | None) -> str:
    material = material or {}
    parsed = material.get("parsed") if isinstance(material.get("parsed"), dict) else {}
    if parsed and parsed.get("matched") is False:
        return ""
    for key in ("date_code", "date"):
        value = parsed.get(key) if key in parsed else material.get(key)
        dt = parse_dt(value)
        if dt:
            return dt.strftime("%Y-%m-%d")
        date_code = date_code_to_iso(clean_text(value))
        if date_code:
            return date_code
    name = clean_text(material.get("file_name") or material.get("material_name") or material.get("name"))
    m = re.search(r"(20\d{2})[-_.年]?(\d{1,2})[-_.月]?(\d{1,2})", name)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"\bd(\d{1,2})[._-](\d{1,2})\b", name, re.I)
    if m:
        return date_code_to_iso(f"d{m.group(1)}.{m.group(2)}")
    return ""


def material_date_mode(config_or_strategy: dict | None) -> str:
    data = config_or_strategy or {}
    strategy = data.get("strategy") if isinstance(data.get("strategy"), dict) else data
    if strategy.get("name_parse_filter_enabled"):
        return "name_parse"
    return strategy.get("material_date_mode") or "platform_created_time"


def material_date(material: dict | None) -> str:
    return platform_material_date(material) or parsed_material_date(material)


def smart_material_date(material: dict | None, config_or_strategy: dict | None = None) -> str:
    if material_date_mode(config_or_strategy) == "name_parse":
        return parsed_material_date(material)
    return platform_material_date(material) or parsed_material_date(material)


def clip_key(material: dict | None) -> str:
    material = material or {}
    parsed = material.get("parsed") if isinstance(material.get("parsed"), dict) else {}
    parts = [parsed.get("material_type"), parsed.get("editor"), parsed.get("operator"), parsed.get("mix_id")]
    parts = [clean_text(x) for x in parts if clean_text(x)]
    if parts:
        return "|".join(parts)
    name = clean_text(material.get("file_name") or material.get("material_name") or material.get("name"))
    name = re.sub(r"\.(mp4|mov|mkv|avi)$", "", name, flags=re.I)
    name = re.sub(r"^\d+[.、\s_-]+", "", name)
    name = re.sub(r"_p(?:\s*\(\d+\))?$", "", name, flags=re.I)
    name = re.sub(r"\s*\(\d+\)$", "", name)
    name = re.sub(r"(20\d{2})[-_.年]?\d{1,2}[-_.月]?\d{1,2}", "", name)
    name = re.sub(r"\bd\d{1,2}[._-]\d{1,2}\b", "", name, flags=re.I)
    name = re.sub(r"[_\-\s]+", "", name)
    tags = material.get("tags") if isinstance(material.get("tags"), list) else []
    if not name and tags:
        name = clean_text(tags[0])
    return name or "unknown"


def smart_clip_key(material: dict | None, config_or_strategy: dict | None = None) -> str:
    material = material or {}
    parsed = material.get("parsed") if isinstance(material.get("parsed"), dict) else {}
    if material_date_mode(config_or_strategy) == "name_parse" and (not parsed or parsed.get("matched") is False):
        return ""
    return clip_key(material)


def normalize_ratio(value: Any, default: float) -> float:
    try:
        number = float(value)
    except Exception:
        return default
    if number > 1:
        number = number / 100
    return max(0.0, number)


def run_records() -> list[dict]:
    rows = read_json("material_runs.json", [])
    return rows if isinstance(rows, list) else []


def successful_upload_records(account_uuid: str = "", plan_id: str = "", product_id: str = "") -> list[dict]:
    rows = []
    for row in run_records():
        if row.get("type") != "upload_material" or row.get("status") != "success":
            continue
        if row.get("verified_in_page") is not True:
            continue
        if account_uuid and row.get("account_uuid") != account_uuid:
            continue
        if plan_id and str(row.get("plan_id") or "") != str(plan_id):
            continue
        if product_id and str(row.get("product_id") or "") != str(product_id):
            continue
        rows.append(row)
    return rows


def material_was_uploaded_today(account_uuid: str, plan_id: str, material_id: str, product_id: str = "") -> bool:
    material_id = str(material_id or "")
    today = today_str()
    for row in successful_upload_records(account_uuid, plan_id, product_id):
        keys = {str(row.get("material_id") or ""), str(row.get("qianchuan_material_id") or "")}
        if material_id in keys and str(row.get("finished_at") or row.get("started_at") or "").startswith(today):
            return True
    return False


def already_added_keys(account_uuid: str, plan_id: str, product_id: str = "", current_materials: list[dict] | None = None) -> set[str]:
    keys = set()
    for row in successful_upload_records(account_uuid, plan_id, product_id):
        keys.update(str(row.get(k) or "") for k in ("material_id", "qianchuan_material_id"))
    for row in current_materials or []:
        if product_id and str(row.get("product_id") or "") != str(product_id):
            continue
        if is_approved_material(row):
            keys.add(material_key(row))
    return {x for x in keys if x}


def load_video_library(account_uuid: str = "") -> list[dict]:
    rows = read_json("qianchuan_video_library.json", [])
    if not isinstance(rows, list):
        return []
    if account_uuid:
        rows = [x for x in rows if x.get("account_uuid") == account_uuid]
    parser = MaterialNameParser()
    out = []
    for item in rows:
        if isinstance(item, dict) and not isinstance(item.get("parsed"), dict):
            item = {**item, "parsed": parser.parse(item.get("material_name") or item.get("file_name") or item.get("name") or "")}
        out.append(item)
    return out


def source_materials(config: dict, account_uuid: str) -> list[dict]:
    source = config.get("material_source") or "qianchuan_video_library"
    if source == "local_registry":
        rows = read_json("material_registry.json", [])
        return rows if isinstance(rows, list) else []
    if source == "mixed":
        local_rows = read_json("material_registry.json", [])
        qianchuan_rows = load_video_library(account_uuid)
        return (local_rows if isinstance(local_rows, list) else []) + qianchuan_rows
    return load_video_library(account_uuid)


def candidate_score(material: dict, config: dict) -> float:
    score = 0.0
    for key in ("cost", "stat_cost", "consume"):
        text = clean_text(material.get(key)).replace(",", "")
        try:
            score += float(text)
            break
        except Exception:
            pass
    tags = material.get("tags") if isinstance(material.get("tags"), list) else []
    hot_types = config.get("weekly_hot_tags") or []
    if (config.get("strategy") or {}).get("weekly_spend_weight_enabled", True):
        score += 100.0 * len(set(tags).intersection(hot_types))
    dt = parse_dt(material.get("created_time") or material.get("created_at") or material.get("modified_at"))
    if dt:
        score += max(0, 30 - (datetime.now() - dt).days)
    return score


class SmartMaterialEngine:
    def build_upload_tasks(self, payload: dict, materials: list[dict], config: dict) -> list[dict]:
        tasks = payload.get("tasks")
        if isinstance(tasks, list) and tasks:
            return tasks
        return []

    def select_for_mode(self, materials: list[dict], config: dict, count: int | None = None) -> list[dict]:
        strategy = config.get("strategy") or {}
        mode = strategy.get("mode") or "ratio_smart_mix"
        batch = max(1, int(count or strategy.get("batch_size") or 20))
        if mode == "date_sequential_all":
            return self._date_mode(materials, strategy, batch)
        return self._ratio_mode(materials, config, batch)

    def replacement_for_failed(
        self,
        failed_material: dict,
        account_uuid: str,
        plan_id: str,
        product_link: dict,
        config: dict,
        current_materials: list[dict],
    ) -> dict | None:
        target_clip = smart_clip_key(failed_material, config)
        target_date = smart_material_date(failed_material, config) or today_str()
        product_id = product_id_of(product_link) or clean_text(failed_material.get("product_id"))
        blocked = already_added_keys(account_uuid, plan_id, product_id, current_materials)
        blocked.add(material_key(failed_material))
        candidates = []
        for item in source_materials(config, account_uuid):
            key = material_key(item)
            if not key or key in blocked:
                continue
            if is_failed_material(item):
                continue
            if smart_clip_key(item, config) != target_clip:
                continue
            if smart_material_date(item, config) != target_date:
                continue
            candidates.append(item)
        candidates.sort(key=lambda item: candidate_score(item, config), reverse=True)
        return deepcopy(candidates[0]) if candidates else None

    def _ratio_mode(self, materials: list[dict], config: dict, batch: int) -> list[dict]:
        strategy = config.get("strategy") or {}
        old_ratio = normalize_ratio(strategy.get("old_material_ratio"), 0.2)
        hot_ratio = normalize_ratio(strategy.get("hot_material_ratio"), 0.3)
        old_count = round(batch * old_ratio)
        hot_count = round(batch * hot_ratio)
        new_count = max(0, batch - old_count - hot_count)
        today = today_str()
        old_items = [x for x in materials if smart_material_date(x, config) and smart_material_date(x, config) < today]
        new_items = [x for x in materials if smart_material_date(x, config) == today or not x.get("used_records")]
        hot_items = sorted(materials, key=lambda x: candidate_score(x, config), reverse=True)
        chosen = []
        chosen.extend(self._with_reason(old_items[:old_count], "old_material", "20% 老素材"))
        chosen.extend(self._with_reason(hot_items[:hot_count], "hot_material", "30% 当下跑量素材"))
        chosen.extend(self._with_reason(new_items[:new_count], "new_material", "50% 新素材"))
        return self._cover_clips(chosen + self._with_reason(materials, "clip_coverage", "每个剪辑尽量覆盖"), batch, config)

    def _date_mode(self, materials: list[dict], strategy: dict, batch: int) -> list[dict]:
        date_range = strategy.get("date_range") or "today"
        order_desc = strategy.get("date_order") != "asc"
        if date_range == "yesterday":
            start = end = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        elif date_range == "last_week":
            now = datetime.now()
            weekday = now.isoweekday()
            end = (now - timedelta(days=weekday)).strftime("%Y-%m-%d")
            start = (now - timedelta(days=weekday + 6)).strftime("%Y-%m-%d")
        elif date_range == "this_month":
            now = datetime.now()
            start = now.replace(day=1).strftime("%Y-%m-%d")
            end = now.strftime("%Y-%m-%d")
        elif date_range == "custom":
            start = strategy.get("date_start") or datetime.now().strftime("%Y-%m-%d")
            end = strategy.get("date_end") or start
            if start > end:
                start, end = end, start
        else:
            days = {"today": 0, "last_3_days": 2, "last_7_days": 6, "last_15_days": 14, "last_30_days": 29}.get(date_range, 0)
            start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
            end = today_str()
        filtered = []
        for item in materials:
            d = smart_material_date(item, strategy)
            if d and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and start <= d <= end:
                filtered.append(item)
        filtered.sort(key=lambda item: (smart_material_date(item, strategy), smart_clip_key(item, strategy), candidate_score(item, {})), reverse=order_desc)
        clip_count = len({smart_clip_key(item, strategy) for item in filtered if smart_clip_key(item, strategy)})
        coverage_batch = max(batch, clip_count)
        return self._cover_clips(self._with_reason(filtered, "date_material", f"按日期加入：{date_range}"), coverage_batch, strategy)

    def _cover_clips(self, materials: list[dict], batch: int, config_or_strategy: dict | None = None) -> list[dict]:
        selected = []
        used_keys = set()
        used_clips = set()
        for item in materials:
            key = material_key(item)
            ckey = smart_clip_key(item, config_or_strategy)
            if key in used_keys or ckey in used_clips:
                continue
            selected.append(item)
            used_keys.add(key)
            used_clips.add(ckey)
            if len(selected) >= batch:
                return selected
        for item in materials:
            key = material_key(item)
            if key in used_keys:
                continue
            selected.append(item)
            used_keys.add(key)
            if len(selected) >= batch:
                return selected
        return selected

    def _with_reason(self, materials: list[dict], category: str, reason: str) -> list[dict]:
        out = []
        for item in materials:
            copy = deepcopy(item)
            copy["selection_category"] = category
            copy["selected_reason"] = reason
            copy["clip_key"] = clip_key(copy)
            copy["material_date"] = material_date(copy)
            out.append(copy)
        return out
