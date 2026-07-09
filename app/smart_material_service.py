from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta
from uuid import uuid4

from .cleanup_service import CleanupService
from .config_store import append_record, read_json, write_json
from .review_checker import ReviewChecker
from .qianchuan_material_uploader import QianchuanMaterialUploader
from .smart_material_engine import clean_text, material_key, smart_clip_key, smart_material_date, source_materials, SmartMaterialEngine
from .smart_material_selector import SmartMaterialSelector


def re_split_tags(value: str) -> list[str]:
    return [x.strip() for x in re.split(r"[\s,，、;；|/\\]+", str(value or "")) if x.strip()]


def re_search_deleted(value: str) -> bool:
    return bool(re.search(r"已删除|deleted|removed", str(value or ""), re.I))


def product_id_from_link(value: dict | None) -> str:
    value = value or {}
    return clean_text(value.get("product_id") or value.get("id") or value.get("productId"))


def product_link_key(value: dict | None) -> str:
    value = value or {}
    direct = clean_text(value.get("__key") or value.get("link_key") or value.get("product_id") or value.get("id") or value.get("url") or value.get("product_url"))
    if direct:
        return direct
    index = clean_text(value.get("product_index") if value.get("product_index") is not None else value.get("index"))
    return f"idx-{index}" if index else ""


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class SmartMaterialService:
    def __init__(self, material_library, qianchuan_client, feishu_service=None, video_library_service=None):
        self.material_library = material_library
        self.qianchuan_client = qianchuan_client
        self.feishu_service = feishu_service
        self.video_library_service = video_library_service
        self.selector = SmartMaterialSelector()
        self.engine = SmartMaterialEngine()
        self.review_checker = ReviewChecker(qianchuan_client, material_library, feishu_service)
        self.cleanup_service = CleanupService(qianchuan_client)
        self.uploader = QianchuanMaterialUploader(qianchuan_client, material_library)

    def get_config(self) -> dict:
        return read_json("smart_material_config.json", {})

    def save_config(self, config: dict) -> dict:
        base = self.get_config()
        old_automation = dict(base.get("automation") or {})
        base.update(config or {})
        strategy = base.setdefault("strategy", {})
        strategy.setdefault("mode", "ratio_smart_mix")
        strategy.setdefault("old_material_ratio", 0.2)
        strategy.setdefault("hot_material_ratio", 0.3)
        strategy.setdefault("new_material_ratio", 0.5)
        strategy.setdefault("batch_size", 20)
        strategy.setdefault("add_interval_minutes", 60)
        strategy.setdefault("review_check_interval_minutes", 10)
        strategy.setdefault("date_range", "today")
        strategy.setdefault("date_start", "")
        strategy.setdefault("date_end", "")
        strategy.setdefault("date_order", "desc")
        strategy.setdefault("material_date_mode", "platform_created_time")
        strategy.setdefault("name_parse_filter_enabled", False)
        automation = base.setdefault("automation", {})
        automation.setdefault("mode", "manual_only")
        automation.setdefault("scheduled_at", "")
        automation.setdefault("run_immediately_on_start", True)
        automation.setdefault("last_run_at", "")
        automation.setdefault("last_run_status", "")
        automation.setdefault("completed_at", "")
        if automation.get("mode") != old_automation.get("mode") or automation.get("scheduled_at") != old_automation.get("scheduled_at"):
            automation["completed_at"] = ""
            automation["last_run_status"] = ""
        base.setdefault("replacement", {})
        base["replacement"].setdefault("enabled", True)
        base["replacement"].setdefault("delete_old_failed_only", True)
        base["replacement"].setdefault("replace_new_failed_same_clip_same_date", True)
        base.setdefault("auto_review_cleanup", {})
        base["auto_review_cleanup"].setdefault("enabled", False)
        base["auto_review_cleanup"].setdefault("plan_ids", [])
        base["auto_review_cleanup"].setdefault("product_ids", [])
        base["auto_review_cleanup"].setdefault("product_link_keys", [])
        base.setdefault("product_link_material_sync", {})
        base["product_link_material_sync"].setdefault("enabled", False)
        base["product_link_material_sync"].setdefault("interval_minutes", 60)
        base["product_link_material_sync"].setdefault("plan_ids", [])
        base["product_link_material_sync"].setdefault("product_ids", [])
        base["product_link_material_sync"].setdefault("product_link_keys", [])
        base["product_link_material_sync"].setdefault("last_run_at", "")
        base["product_link_material_sync"].setdefault("last_run_status", "")
        write_json("smart_material_config.json", base)
        return base

    def get_mapping(self) -> list[dict]:
        data = read_json("plan_link_tag_mapping.json", [])
        return data if isinstance(data, list) else []

    def save_mapping(self, mapping: dict) -> dict:
        mappings = self.get_mapping()
        key = (mapping.get("account_uuid"), mapping.get("plan_id"))
        mappings = [x for x in mappings if (x.get("account_uuid"), x.get("plan_id")) != key]
        mappings.append(mapping)
        write_json("plan_link_tag_mapping.json", mappings)
        return mapping

    def preview_selection(self, payload: dict | None = None) -> dict:
        return {"ok": False, "error": "PREVIEW_DISABLED", "message": "智能上素材预览已停用，请执行真实上传"}

    def select_materials(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        config = self.get_config()
        if isinstance(payload.get("config"), dict):
            config.update(payload["config"])
        if (config.get("strategy") or {}).get("mode") == "custom_strategy":
            return {"ok": False, "error": "CUSTOM_STRATEGY_NOT_READY", "message": "自定义策略尚未完成，不能真实执行"}
        if (config.get("material_source") or payload.get("material_source")) == "local_registry":
            materials = self.material_library.filter_items(payload.get("filters") or {})
            selected = self.selector.select(materials, config, payload.get("mapping"))
        else:
            materials = source_materials(config, payload.get("account_uuid") or config.get("account_uuid", ""))
            selected = {
                "mode": (config.get("strategy") or {}).get("mode") or "ratio_smart_mix",
                "selected_materials": self.engine.select_for_mode(materials, config),
                "message": "已按千川视频库素材策略生成选择结果",
            }
        if not selected.get("selected_materials"):
            return {"ok": False, "error": "NO_MATERIAL_SELECTED", "message": "没有可上传素材，请先扫描素材库并检查筛选/标签配置"}
        return {"ok": True, "data": selected}

    def run_once(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        config = self.get_config()
        if isinstance(payload.get("config"), dict):
            config.update(payload["config"])
        account_uuid = payload.get("account_uuid") or config.get("account_uuid", "")
        plan_id = payload.get("plan_id") or config.get("plan_id", "")
        run = {
            "run_id": f"smart_{uuid4().hex[:12]}",
            "type": "smart_material",
            "source": "智贸千川控制台",
            "status": "running",
            "account_uuid": account_uuid,
            "plan_id": plan_id,
            "plan_name": payload.get("plan_name", ""),
            "product_id": payload.get("product_id", ""),
            "selected_materials": [],
            "uploaded_materials": [],
            "failed_materials": [],
            "started_at": started_at,
            "finished_at": "",
            "error": "",
        }
        if not account_uuid:
            return self._finish(run, "failed", "ACCOUNT_REQUIRED: 未选择账号")
        login = asyncio.run(self.qianchuan_client.check_login(account_uuid))
        if not login.get("ok"):
            return self._finish(run, "failed", f"{login.get('error')}: {login.get('message')}")
        refresh_result = self._refresh_platform_materials_if_needed(account_uuid, config, payload)
        if refresh_result and not refresh_result.get("ok"):
            return self._finish(run, "failed", f"{refresh_result.get('error')}: {refresh_result.get('message')}")
        tasks = payload.get("tasks") if isinstance(payload.get("tasks"), list) else []
        if not tasks:
            task_result = self._build_auto_tasks(account_uuid, plan_id, config, payload)
            if not task_result.get("ok"):
                return self._finish(run, "failed", f"{task_result.get('error')}: {task_result.get('message')}")
            tasks = task_result.get("tasks") or []
        selection = self.select_materials(payload)
        if not selection.get("ok"):
            return self._finish(run, "failed", f"{selection.get('error')}: {selection.get('message')}")
        selected_materials = selection["data"].get("selected_materials") or []
        run["selected_materials"] = selected_materials
        upload_result = self.upload_materials(
            {
                "account_uuid": account_uuid,
                "tasks": tasks,
                "materials": selected_materials,
                "allow_duplicate": bool(payload.get("allow_duplicate")),
                "config": config,
            }
        )
        for record in upload_result.get("records") or []:
            if record.get("status") in {"success", "skipped"}:
                run["uploaded_materials"].append(record)
            else:
                run["failed_materials"].append(record)
        status = "success" if run["uploaded_materials"] and not run["failed_materials"] else "failed"
        error = "" if status == "success" else f"{len(run['failed_materials'])} 个素材上传失败"
        return self._finish(run, status, error)

    def _refresh_platform_materials_if_needed(self, account_uuid: str, config: dict, payload: dict) -> dict | None:
        source = config.get("material_source") or payload.get("material_source") or "qianchuan_video_library"
        if source == "local_registry" or not self.video_library_service:
            return None
        if payload.get("skip_video_library_refresh"):
            return None
        strategy = config.get("strategy") or {}
        return self.video_library_service.fetch(
            account_uuid,
            {
                "keyword": "",
                "force_latest": True,
                "max_pages": int(payload.get("max_pages") or strategy.get("auto_fetch_pages") or 10),
                "page_size": int(payload.get("page_size") or 50),
                "capture_seconds": int(payload.get("capture_seconds") or 10),
            },
        )

    def _build_auto_tasks(self, account_uuid: str, plan_id: str, config: dict, payload: dict) -> dict:
        plan_ids = []
        if plan_id:
            plan_ids = [plan_id]
        else:
            scope = config.get("plan_scope") or {}
            plan_ids = [str(x) for x in scope.get("plan_ids") or [] if str(x)]
        if not plan_ids:
            return {"ok": False, "error": "PLAN_REQUIRED", "message": "未提供计划 ID，也没有配置自动执行计划范围"}
        selected = self.select_materials({**payload, "account_uuid": account_uuid, "config": config})
        if not selected.get("ok"):
            return selected
        materials = selected["data"].get("selected_materials") or []
        tasks = []
        for current_plan_id in plan_ids:
            links = asyncio.run(self.qianchuan_client.fetch_plan_product_links(account_uuid, current_plan_id))
            if not links.get("ok"):
                return {"ok": False, "error": links.get("error"), "message": links.get("message"), "data": links.get("data")}
            product_links = links.get("data") or [{"product_id": "", "product_name": "计划默认素材入口", "product_index": 0}]
            upload_scope = config.get("upload_scope") or {}
            scoped_keys = {str(x) for x in upload_scope.get("product_link_keys") or [] if str(x)}
            scoped_ids = {str(x) for x in upload_scope.get("product_ids") or [] if str(x)}
            if scoped_keys or scoped_ids:
                product_links = [
                    link
                    for link in product_links
                    if product_link_key(link) in scoped_keys or product_id_from_link(link) in scoped_ids
                ]
            for link in product_links:
                tasks.append(
                    {
                        "account_uuid": account_uuid,
                        "plan_id": current_plan_id,
                        "plan_name": payload.get("plan_name", ""),
                        "product_link": link,
                        "materials": materials,
                    }
                )
        return {"ok": True, "tasks": tasks}

    def upload_materials(self, payload: dict) -> dict:
        payload = payload or {}
        prepared = self._prepare_upload_payload(payload)
        if not prepared.get("tasks"):
            return {
                "status": "failed",
                "task_count": 0,
                "record_count": 0,
                "success_count": 0,
                "skipped_count": len(prepared.get("skipped_tasks") or []),
                "failed_count": 0,
                "tasks": [],
                "records": [],
                "skipped_tasks": prepared.get("skipped_tasks") or [],
                "message": prepared.get("message") or "没有可执行的商品入口任务",
            }
        cleanup_result = None
        if self._auto_cleanup_enabled(prepared.get("config") or {}, payload):
            cleanup_result = self._cleanup_selected_failed_materials(prepared)
        result = self.uploader.upload(prepared)
        result["skipped_tasks"] = prepared.get("skipped_tasks") or []
        result["cleanup_result"] = cleanup_result
        result["config_summary"] = prepared.get("config_summary") or {}
        if prepared.get("skipped_tasks"):
            result["skipped_task_count"] = len(prepared.get("skipped_tasks") or [])
        return result

    def _prepare_upload_payload(self, payload: dict) -> dict:
        config = self.get_config()
        if isinstance(payload.get("config"), dict):
            config.update(payload["config"])
        account_uuid = payload.get("account_uuid") or config.get("account_uuid", "")
        raw_tasks = payload.get("tasks") if isinstance(payload.get("tasks"), list) else []
        global_materials = payload.get("materials") if isinstance(payload.get("materials"), list) else []
        if not global_materials:
            global_materials = source_materials(config, account_uuid)
        tasks = []
        skipped = []
        for index, task in enumerate(raw_tasks, start=1):
            if not isinstance(task, dict):
                skipped.append({"index": index, "reason": "BAD_TASK", "message": "任务格式异常"})
                continue
            product_link = task.get("product_link") if isinstance(task.get("product_link"), dict) else {}
            if self._is_deleted_product_link(product_link):
                skipped.append({"index": index, "reason": "PRODUCT_LINK_DELETED", "task": task, "message": "商品入口已删除，已跳过"})
                continue
            product_id = clean_text(product_link.get("product_id") or product_link.get("id"))
            if not product_id:
                skipped.append({"index": index, "reason": "PRODUCT_ID_REQUIRED", "task": task, "message": "未识别到真实商品 ID，已跳过默认入口"})
                continue
            task_materials = task.get("materials") if isinstance(task.get("materials"), list) else global_materials
            materials = self._select_task_materials(task_materials, config)
            if not materials:
                skipped.append({"index": index, "reason": "NO_MATERIAL_MATCHED", "task": task, "message": "标签/日期/顺序条件下没有匹配素材"})
                continue
            tasks.append(
                {
                    **task,
                    "account_uuid": task.get("account_uuid") or account_uuid,
                    "product_link": product_link,
                    "materials": materials,
                    "selection_rule": self._selection_summary(config),
                }
            )
        return {
            **payload,
            "account_uuid": account_uuid,
            "config": config,
            "tasks": tasks,
            "materials": global_materials,
            "skipped_tasks": skipped,
            "config_summary": self._selection_summary(config),
            "message": "已按标签、日期、顺序和商品入口生成真实上传任务",
        }

    def _select_task_materials(self, materials: list[dict], config: dict) -> list[dict]:
        strategy = config.get("strategy") or {}
        batch = max(1, int(strategy.get("batch_size") or 20))
        filtered = []
        for item in materials or []:
            if not isinstance(item, dict):
                continue
            if not self._matches_material_tag(item, config.get("material_tag") or ""):
                continue
            if not self._matches_material_date(item, strategy):
                continue
            filtered.append(item)
        reverse = (strategy.get("date_order") or "desc") != "asc"
        filtered.sort(key=lambda item: (smart_material_date(item, strategy), smart_clip_key(item, strategy), material_key(item)), reverse=reverse)
        selected = self.engine.select_for_mode(filtered, config, batch)
        for item in selected:
            item["material_date"] = smart_material_date(item, strategy)
            item["clip_key"] = smart_clip_key(item, strategy)
        return selected

    def _matches_material_tag(self, material: dict, tag_value: str) -> bool:
        terms = [x for x in re_split_tags(tag_value) if x]
        if not terms:
            return True
        parsed = material.get("parsed") if isinstance(material.get("parsed"), dict) else {}
        tag_list = material.get("tags") if isinstance(material.get("tags"), list) else []
        text = " ".join(
            clean_text(x)
            for x in [
                material.get("file_name"),
                material.get("material_name"),
                material.get("name"),
                material.get("title"),
                material.get("qianchuan_material_id"),
                material.get("material_id"),
                parsed.get("material_type"),
                parsed.get("editor"),
                parsed.get("operator"),
                parsed.get("mix_id"),
                " ".join(str(x) for x in tag_list),
            ]
            if clean_text(x)
        ).lower()
        return all(term.lower() in text for term in terms)

    def _matches_material_date(self, material: dict, strategy: dict | str) -> bool:
        if isinstance(strategy, dict):
            date_range = strategy.get("date_range") or "today"
            custom_start = strategy.get("date_start") or ""
            custom_end = strategy.get("date_end") or ""
        else:
            date_range = strategy or "today"
            custom_start = ""
            custom_end = ""
        current = smart_material_date(material, strategy)
        if not current:
            return False
        today = datetime.now()
        if date_range == "yesterday":
            start = end = (today.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)).strftime("%Y-%m-%d")
        elif date_range == "last_week":
            weekday = today.isoweekday()
            end = (today.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=weekday)).strftime("%Y-%m-%d")
            start = (today.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=weekday + 6)).strftime("%Y-%m-%d")
        elif date_range == "this_month":
            start = today.replace(day=1).strftime("%Y-%m-%d")
            end = today.strftime("%Y-%m-%d")
        elif date_range == "custom":
            start = custom_start or today.strftime("%Y-%m-%d")
            end = custom_end or start
            if start > end:
                start, end = end, start
        else:
            days = {"today": 0, "last_3_days": 2, "last_7_days": 6, "last_15_days": 14, "last_30_days": 29}.get(date_range, 0)
            start = (today.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)).strftime("%Y-%m-%d")
            end = today.strftime("%Y-%m-%d")
        return start <= current <= end

    def _selection_summary(self, config: dict) -> dict:
        strategy = config.get("strategy") or {}
        return {
            "mode": strategy.get("mode") or "ratio_smart_mix",
            "material_tag": config.get("material_tag") or "",
            "date_range": strategy.get("date_range") or "today",
            "date_start": strategy.get("date_start") or "",
            "date_end": strategy.get("date_end") or "",
            "date_order": strategy.get("date_order") or "desc",
            "material_date_mode": strategy.get("material_date_mode") or "platform_created_time",
            "name_parse_filter_enabled": bool(strategy.get("name_parse_filter_enabled")),
            "batch_size": strategy.get("batch_size") or 20,
        }

    def _is_deleted_product_link(self, product_link: dict) -> bool:
        text = " ".join(clean_text(product_link.get(k)) for k in ("product_name", "name", "title", "raw_text", "status", "review_status", "source"))
        return bool(product_link.get("is_deleted") or product_link.get("deleted") or product_link.get("disabled") or re_search_deleted(text))

    def _auto_cleanup_enabled(self, config: dict, payload: dict) -> bool:
        cleanup = payload.get("auto_review_cleanup") or config.get("auto_review_cleanup") or {}
        legacy = payload.get("cleanup") or config.get("cleanup") or {}
        return bool(cleanup.get("enabled") or legacy.get("cleanup_enabled"))

    def _cleanup_selected_failed_materials(self, prepared: dict) -> dict:
        config = prepared.get("config") or {}
        by_plan: dict[str, set[str]] = {}
        for task in prepared.get("tasks") or []:
            plan_id = str(task.get("plan_id") or "")
            product_id = product_id_from_link(task.get("product_link") or {})
            if plan_id and product_id:
                by_plan.setdefault(plan_id, set()).add(product_id)
        results = []
        for plan_id, product_ids in by_plan.items():
            results.append(
                self.check_review_once(
                    {
                        "account_uuid": prepared.get("account_uuid"),
                        "plan_id": plan_id,
                        "product_ids": list(product_ids),
                        "config": config,
                    }
                )
            )
        failed = [x for x in results if x.get("status") not in {"success"}]
        return {
            "status": "partial_failed" if failed else "success",
            "plan_count": len(results),
            "results": results,
        }

    def preview_product_link_material_sync(self, payload: dict | None = None) -> dict:
        return self._product_link_material_sync(payload or {}, execute=False)

    def run_product_link_material_sync(self, payload: dict | None = None) -> dict:
        return self._product_link_material_sync(payload or {}, execute=True)

    def _product_link_material_sync(self, payload: dict, execute: bool) -> dict:
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        config = self.get_config()
        if isinstance(payload.get("config"), dict):
            config.update(payload["config"])
        account_uuid = payload.get("account_uuid") or config.get("account_uuid", "")
        run_id = f"link_sync_{uuid4().hex[:12]}"
        if not account_uuid:
            return {
                "status": "failed",
                "error": "ACCOUNT_REQUIRED",
                "message": "未选择千川账号",
                "started_at": started_at,
                "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        login_warning = ""
        try:
            login = asyncio.run(self.qianchuan_client.check_login(account_uuid))
            if not login.get("ok"):
                login_warning = f"{login.get('error') or 'LOGIN_CHECK_WARNING'}: {login.get('message') or '登录检测未通过，继续以计划页读取结果为准'}"
        except Exception as exc:
            login_warning = f"LOGIN_CHECK_EXCEPTION: {exc}"
        scope = self._product_link_sync_scope(account_uuid, config, payload)
        plans = scope.get("plans") or []
        links = scope.get("product_links") or []
        if not plans or not links:
            result = {
                "status": "failed",
                "error": "SYNC_SCOPE_REQUIRED",
                "message": "请至少选择一个计划和两个可用商品入口",
                "started_at": started_at,
                "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "plan_count": len(plans),
                "link_count": len(links),
                "tasks": [],
                "records": [],
            }
            if execute:
                append_record("material_runs.json", {"run_id": run_id, "type": "product_link_material_sync", **result})
            return result

        tasks: list[dict] = []
        plan_results: list[dict] = []
        material_row_count = 0
        approved_material_count = 0
        skipped_links = [x for x in scope.get("skipped_links") or []]
        for plan in plans:
            plan_id = clean_text(plan.get("plan_id") or plan.get("id"))
            if not plan_id:
                continue
            plan_links = [
                self._normalize_sync_product_link(link, plan)
                for link in links
                if clean_text(link.get("plan_id") or plan_id) == plan_id
            ]
            plan_links = [link for link in plan_links if product_id_from_link(link) and not self._is_deleted_product_link(link)]
            if len(plan_links) < 2:
                plan_results.append(
                    {
                        "plan_id": plan_id,
                        "plan_name": plan.get("plan_name") or plan_id,
                        "status": "skipped",
                        "message": "同一计划下少于 2 个可同步商品入口",
                        "link_count": len(plan_links),
                        "task_count": 0,
                        "add_count": 0,
                    }
                )
                continue
            material_result = asyncio.run(self.qianchuan_client.fetch_plan_materials(account_uuid, plan_id))
            if not material_result.get("ok"):
                plan_results.append(
                    {
                        "plan_id": plan_id,
                        "plan_name": plan.get("plan_name") or plan_id,
                        "status": "failed",
                        "message": material_result.get("message") or material_result.get("error") or "读取计划素材失败",
                        "error": material_result.get("error"),
                        "link_count": len(plan_links),
                        "task_count": 0,
                        "add_count": 0,
                    }
                )
                continue
            rows = material_result.get("data") or []
            material_row_count += len(rows)
            by_product: dict[str, dict[str, dict]] = {product_id_from_link(link): {} for link in plan_links}
            source_by_key: dict[str, dict] = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                product_id = clean_text(row.get("product_id"))
                if not self._is_approved_plan_material(row):
                    continue
                key = self._sync_material_key(row)
                if not key:
                    continue
                material = self._material_from_plan_row(row)
                shared_count = self._row_shared_product_count(row)
                if not product_id and shared_count >= len(plan_links):
                    for current_product_id in by_product:
                        by_product[current_product_id][key] = material
                    source_by_key.setdefault(key, {**material, "source_product_id": "shared"})
                    continue
                if product_id not in by_product:
                    continue
                by_product[product_id][key] = material
                source_by_key.setdefault(key, {**material, "source_product_id": product_id})
            approved_material_count += sum(len(items) for items in by_product.values())
            union_keys = set().union(*(set(items.keys()) for items in by_product.values())) if by_product else set()
            plan_add_count = 0
            plan_task_count = 0
            for link in plan_links:
                product_id = product_id_from_link(link)
                own_keys = set(by_product.get(product_id) or {})
                missing_keys = [key for key in union_keys if key not in own_keys]
                materials = []
                for key in missing_keys:
                    material = dict(source_by_key.get(key) or {})
                    if not material:
                        continue
                    material["selected_reason"] = "product_link_material_sync"
                    material["selection_category"] = "link_sync"
                    material["sync_target_product_id"] = product_id
                    materials.append(material)
                if not materials:
                    continue
                plan_add_count += len(materials)
                plan_task_count += 1
                tasks.append(
                    {
                        "account_uuid": account_uuid,
                        "plan_id": plan_id,
                        "plan_name": plan.get("plan_name") or plan_id,
                        "product_link": link,
                        "materials": materials,
                        "material_source": "product_link_material_sync",
                        "allow_duplicate": False,
                    }
                )
            plan_results.append(
                {
                    "plan_id": plan_id,
                    "plan_name": plan.get("plan_name") or plan_id,
                    "status": "ready" if plan_add_count else "no_diff",
                    "message": "已生成入口差集补齐任务" if plan_add_count else "选中入口已互相覆盖过审素材",
                    "link_count": len(plan_links),
                    "material_row_count": len(rows),
                    "approved_material_count": sum(len(items) for items in by_product.values()),
                    "task_count": plan_task_count,
                    "add_count": plan_add_count,
                }
            )

        result = {
            "status": "success" if execute else "preview",
            "run_id": run_id,
            "started_at": started_at,
            "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "account_uuid": account_uuid,
            "plan_count": len(plans),
            "link_count": len(links),
            "material_row_count": material_row_count,
            "approved_material_count": approved_material_count,
            "task_count": len(tasks),
            "add_count": sum(len(task.get("materials") or []) for task in tasks),
            "skipped_links": skipped_links,
            "login_warning": login_warning,
            "plan_results": plan_results,
            "tasks": tasks,
            "records": [],
            "message": "",
        }
        if not tasks:
            result["message"] = "没有需要补齐的过审素材"
            if execute:
                append_record("material_runs.json", {"type": "product_link_material_sync", **result})
            return result
        if not execute:
            result["message"] = f"预览完成，预计补齐 {result['add_count']} 条素材"
            return result

        upload_result = self.uploader.upload(
            {
                "account_uuid": account_uuid,
                "tasks": tasks,
                "allow_duplicate": False,
                "execution_id": run_id,
                "config_summary": {
                    "mode": "product_link_material_sync",
                    "material_tag": "approved_materials_in_selected_product_links",
                    "date_range": "current_plan_materials",
                    "date_order": "diff",
                },
            }
        )
        result.update(
            {
                "status": upload_result.get("status") or "failed",
                "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "record_count": upload_result.get("record_count", 0),
                "success_count": upload_result.get("success_count", 0),
                "skipped_count": upload_result.get("skipped_count", 0),
                "failed_count": upload_result.get("failed_count", 0),
                "records": upload_result.get("records") or [],
                "upload_result": upload_result,
                "message": f"商品入口素材同步完成：预计补齐 {result['add_count']} 条，成功 {upload_result.get('success_count', 0)} 条，跳过 {upload_result.get('skipped_count', 0)} 条，失败 {upload_result.get('failed_count', 0)} 条",
            }
        )
        append_record("material_runs.json", {"type": "product_link_material_sync", **result})
        return result

    def _product_link_sync_scope(self, account_uuid: str, config: dict, payload: dict) -> dict:
        sync_cfg = payload.get("product_link_material_sync") if isinstance(payload.get("product_link_material_sync"), dict) else config.get("product_link_material_sync") or {}
        raw_plans = payload.get("plans") if isinstance(payload.get("plans"), list) else []
        plan_ids = [
            clean_text(x)
            for x in (
                payload.get("plan_ids")
                or sync_cfg.get("plan_ids")
                or (config.get("plan_scope") or {}).get("plan_ids")
                or ([config.get("plan_id")] if config.get("plan_id") else [])
            )
            if clean_text(x)
        ]
        plans = []
        for plan in raw_plans:
            if not isinstance(plan, dict):
                continue
            plan_id = clean_text(plan.get("plan_id") or plan.get("id") or plan.get("ad_id"))
            if not plan_id:
                continue
            plans.append({"plan_id": plan_id, "plan_name": clean_text(plan.get("plan_name") or plan.get("name") or plan_id)})
        if not plans:
            plans = [{"plan_id": plan_id, "plan_name": plan_id} for plan_id in plan_ids]
        selected_plan_ids = {clean_text(plan.get("plan_id")) for plan in plans if clean_text(plan.get("plan_id"))}

        raw_links = payload.get("product_links") if isinstance(payload.get("product_links"), list) else []
        selected_keys = {
            clean_text(x)
            for x in (payload.get("product_link_keys") or sync_cfg.get("product_link_keys") or (config.get("upload_scope") or {}).get("product_link_keys") or [])
            if clean_text(x)
        }
        selected_product_ids = {
            clean_text(x)
            for x in (payload.get("product_ids") or sync_cfg.get("product_ids") or (config.get("upload_scope") or {}).get("product_ids") or [])
            if clean_text(x)
        }
        fetched_from_scope = False
        if not raw_links and selected_plan_ids:
            fetched_from_scope = True
            for plan in plans:
                result = asyncio.run(self.qianchuan_client.fetch_plan_product_links(account_uuid, plan["plan_id"]))
                if result.get("ok"):
                    for link in result.get("data") or []:
                        raw_links.append({**(link or {}), "plan_id": plan["plan_id"], "plan_name": plan["plan_name"]})

        links = []
        skipped = []
        for index, link in enumerate(raw_links, start=1):
            if not isinstance(link, dict):
                continue
            plan = next((item for item in plans if clean_text(item.get("plan_id")) == clean_text(link.get("plan_id"))), None)
            if not plan and len(plans) == 1:
                plan = plans[0]
            normalized = self._normalize_sync_product_link(link, plan or {})
            key = product_link_key(normalized)
            product_id = product_id_from_link(normalized)
            if fetched_from_scope and selected_keys and key not in selected_keys:
                continue
            if fetched_from_scope and selected_product_ids and product_id not in selected_product_ids:
                continue
            if self._is_deleted_product_link(normalized):
                skipped.append({"index": index, "reason": "PRODUCT_LINK_DELETED", "product_link": normalized})
                continue
            if not product_id:
                skipped.append({"index": index, "reason": "PRODUCT_ID_REQUIRED", "product_link": normalized})
                continue
            links.append(normalized)
        if not plans:
            link_plan_ids = []
            for link in links:
                plan_id = clean_text(link.get("plan_id"))
                if plan_id and plan_id not in link_plan_ids:
                    link_plan_ids.append(plan_id)
            plans = [{"plan_id": plan_id, "plan_name": plan_id} for plan_id in link_plan_ids]
        return {"plans": plans, "product_links": links, "skipped_links": skipped}

    def _normalize_sync_product_link(self, link: dict, plan: dict | None = None) -> dict:
        plan = plan or {}
        plan_id = clean_text(link.get("plan_id") or plan.get("plan_id"))
        product_id = product_id_from_link(link)
        product_index = link.get("product_index") if link.get("product_index") is not None else link.get("index")
        raw_key = product_link_key(link)
        canonical_key = raw_key if "::" in raw_key else (f"{plan_id}::{product_id}" if plan_id and product_id else raw_key)
        return {
            **link,
            "__key": canonical_key,
            "plan_id": plan_id,
            "plan_name": clean_text(link.get("plan_name") or plan.get("plan_name")),
            "product_id": product_id,
            "product_index": product_index if product_index is not None else "",
            "product_name": clean_text(link.get("product_name") or link.get("name") or link.get("title") or product_id),
            "product_url": clean_text(link.get("product_url") or link.get("url")),
            "link_key": canonical_key,
        }

    def _sync_material_key(self, row: dict) -> str:
        return clean_text(row.get("qianchuan_material_id") or row.get("material_id") or row.get("video_id") or row.get("item_id"))

    def _row_shared_product_count(self, row: dict) -> int:
        text = " ".join(clean_text(row.get(k)) for k in ("tag", "raw_text"))
        match = re.search(r"共\s*(\d+)\s*个商品", text)
        return _safe_int(match.group(1), 0) if match else 0

    def _material_from_plan_row(self, row: dict) -> dict:
        key = self._sync_material_key(row)
        name = clean_text(row.get("material_name") or row.get("file_name") or row.get("name") or key)
        video_id = clean_text(row.get("video_id") or row.get("item_id"))
        return {
            "material_id": key,
            "qianchuan_material_id": key,
            "video_search_key": key,
            "video_id": video_id,
            "item_id": video_id,
            "material_name": name,
            "file_name": name,
            "review_status": clean_text(row.get("review_status") or "审核通过"),
            "source": "product_link_material_sync",
            "raw_text": clean_text(row.get("raw_text")),
        }

    def _is_approved_plan_material(self, row: dict) -> bool:
        text = clean_text(" ".join(clean_text(row.get(k)) for k in ("review_status", "raw_text"))).lower()
        if not text:
            return False
        if re.search(r"未通过|不通过|不过审|审核失败|审核拒绝|拒审|已删除|deleted|removed|reject|failed", text, re.I):
            return False
        return bool(re.search(r"审核通过|已通过|通过|正常|ok|approved|approve", text, re.I))

    def check_review_once(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        config = payload.get("config") if isinstance(payload.get("config"), dict) else self.get_config()
        scope = payload.get("auto_review_cleanup") or config.get("auto_review_cleanup") or {}
        plan_ids = [str(x) for x in payload.get("plan_ids") or scope.get("plan_ids") or [] if str(x)]
        if not plan_ids and payload.get("plan_id"):
            plan_ids = [str(payload.get("plan_id"))]
        if not plan_ids and config.get("plan_id"):
            plan_ids = [str(config.get("plan_id"))]
        if len(plan_ids) > 1:
            results = []
            for plan_id in plan_ids:
                current_payload = {
                    **payload,
                    "account_uuid": payload.get("account_uuid") or scope.get("account_uuid") or config.get("account_uuid"),
                    "plan_id": plan_id,
                    "product_ids": scope.get("product_ids") or payload.get("product_ids") or [],
                    "config": config,
                }
                results.append(self.review_checker.check_once(current_payload))
            failed = [x for x in results if x.get("status") not in {"success"}]
            result = {
                "status": "partial_failed" if failed else "success",
                "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "plan_count": len(plan_ids),
                "results": results,
                "message": f"已检查 {len(plan_ids)} 个计划，异常 {len(failed)} 个",
            }
        else:
            if plan_ids:
                payload = {**payload, "plan_id": plan_ids[0], "product_ids": scope.get("product_ids") or payload.get("product_ids") or []}
            result = self.review_checker.check_once(payload)
        append_record("material_runs.json", {"run_id": f"review_{uuid4().hex[:12]}", "type": "review_check", "status": result.get("status"), "started_at": result.get("checked_at"), "finished_at": result.get("checked_at"), "result": result})
        return result

    def cleanup_once(self, payload: dict | None = None) -> dict:
        result = self.cleanup_service.run_once(payload)
        append_record("material_runs.json", {"run_id": f"cleanup_{uuid4().hex[:12]}", "type": "cleanup", "status": result.get("status"), "started_at": result.get("checked_at"), "finished_at": result.get("checked_at"), "result": result})
        return result

    def list_runs(self, limit: int = 50) -> list[dict]:
        return read_json("material_runs.json", [])[: max(1, min(int(limit or 50), 500))]

    def clear_runs(self) -> None:
        write_json("material_runs.json", [])

    def _finish(self, run: dict, status: str, error: str) -> dict:
        run["status"] = status
        run["error"] = error
        run["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        append_record("material_runs.json", run)
        return run
