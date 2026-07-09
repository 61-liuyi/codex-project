from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta

from .smart_material_engine import candidate_score, smart_clip_key, smart_material_date, material_key


class SmartMaterialSelector:
    def select(self, materials: list[dict], config: dict, mapping: dict | None = None) -> dict:
        strategy = config.get("strategy") or {}
        mode = strategy.get("mode") or "ratio_smart_mix"
        if mode == "custom_strategy":
            return {
                "mode": mode,
                "selected_materials": [],
                "message": "Custom strategy is saved only and is not executable yet.",
            }

        if mapping and mapping.get("enabled"):
            materials = self._apply_tag_mapping(materials, mapping)

        if mode == "date_sequential_all":
            selected = self._select_date_sequential(materials, strategy)
        else:
            selected = self._select_ratio_mix(materials, strategy)

        return {
            "mode": mode,
            "selected_materials": selected,
            "message": f"已按策略选择 {len(selected)} 个素材，等待真实上传流程执行。",
        }

    def _batch_size(self, strategy: dict) -> int:
        return max(1, int(strategy.get("batch_size") or 20))

    def _select_date_sequential(self, materials: list[dict], strategy: dict) -> list[dict]:
        date_range = strategy.get("date_range") or "today"
        reverse = strategy.get("date_order") != "asc"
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
            end = datetime.now().strftime("%Y-%m-%d")
        items = [
            item for item in materials
            if smart_material_date(item, strategy) and start <= smart_material_date(item, strategy) <= end
        ]
        items.sort(key=lambda item: (smart_material_date(item, strategy), smart_clip_key(item, strategy), candidate_score(item, {})), reverse=reverse)
        annotated = [
            self._annotate(item, "new_material" if not item.get("used_records") else "old_material", "date_order_and_editor_coverage")
            for item in items
        ]
        clip_count = len({smart_clip_key(item, strategy) for item in annotated if smart_clip_key(item, strategy)})
        return self._ensure_clip_coverage(annotated, max(self._batch_size(strategy), clip_count), strategy)

    def _select_ratio_mix(self, materials: list[dict], strategy: dict) -> list[dict]:
        batch = self._batch_size(strategy)
        old_count = round(batch * float(strategy.get("old_material_ratio", 0.2)))
        hot_count = round(batch * float(strategy.get("hot_material_ratio", 0.3)))
        new_count = max(0, batch - old_count - hot_count)

        old_items = [x for x in materials if x.get("used_records")]
        new_items = [x for x in materials if not x.get("used_records")]
        hot_items = sorted(old_items, key=lambda x: self._spend(x), reverse=True)

        selected = (
            [self._annotate(x, "old_material", "ratio_old_material") for x in old_items[:old_count]]
            + [self._annotate(x, "hot_material", "weekly_spend_weight") for x in hot_items[:hot_count]]
            + [self._annotate(x, "new_material", "ratio_new_material") for x in new_items[:new_count]]
        )
        filler = (
            [self._annotate(x, "new_material", "editor_coverage_filler") for x in new_items]
            + [self._annotate(x, "old_material", "editor_coverage_filler") for x in old_items]
        )
        return self._ensure_editor_coverage(selected + filler, batch)

    def _ensure_editor_coverage(self, items: list[dict], batch: int) -> list[dict]:
        by_editor = defaultdict(list)
        for item in items:
            editor = (item.get("parsed") or {}).get("editor") or "unknown"
            by_editor[editor].append(item)

        selected = []
        used = set()
        for group in by_editor.values():
            if len(selected) >= batch:
                break
            item = group[0]
            key = item.get("material_id") or item.get("file_path")
            if key not in used:
                if item.get("selected_reason") == "editor_coverage_filler":
                    item = self._with_reason(item, "editor_coverage")
                selected.append(item)
                used.add(key)

        for item in items:
            if len(selected) >= batch:
                break
            key = item.get("material_id") or item.get("file_path")
            if key not in used:
                selected.append(item)
                used.add(key)
        return selected[:batch]

    def _ensure_clip_coverage(self, items: list[dict], batch: int, strategy: dict | None = None) -> list[dict]:
        selected = []
        used_keys = set()
        used_clips = set()
        for item in items:
            key = material_key(item)
            current_clip = smart_clip_key(item, strategy)
            if not key or key in used_keys or current_clip in used_clips:
                continue
            selected.append(item)
            used_keys.add(key)
            used_clips.add(current_clip)
            if len(selected) >= batch:
                return selected
        for item in items:
            key = material_key(item)
            if not key or key in used_keys:
                continue
            selected.append(item)
            used_keys.add(key)
            if len(selected) >= batch:
                return selected
        return selected

    def _apply_tag_mapping(self, materials: list[dict], mapping: dict) -> list[dict]:
        allowed = set()
        for link in mapping.get("links") or []:
            if link.get("enabled", True):
                allowed.update(link.get("allowed_tags") or [])
        if not allowed:
            return materials
        return [x for x in materials if allowed.intersection((x.get("parsed") or {}).get("tags") or [])]

    def _annotate(self, material: dict, category: str, reason: str) -> dict:
        item = deepcopy(material)
        parsed = item.get("parsed") or {}
        item["selection_category"] = category
        item["selected_reason"] = reason
        item["preview"] = {
            "file_name": item.get("file_name", ""),
            "editor": parsed.get("editor", ""),
            "operator": parsed.get("operator", ""),
            "mix_id": parsed.get("mix_id", ""),
            "date_code": parsed.get("date_code", ""),
            "category": category,
            "reason": reason,
        }
        return item

    def _with_reason(self, material: dict, reason: str) -> dict:
        item = deepcopy(material)
        item["selected_reason"] = reason
        item.setdefault("preview", {})["reason"] = reason
        return item

    def _spend(self, material: dict) -> float:
        records = material.get("used_records") or []
        return sum(float(x.get("cost") or 0) for x in records)
