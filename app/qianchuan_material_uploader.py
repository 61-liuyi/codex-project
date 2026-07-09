from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import uuid4

from .qianchuan_upload_result_store import append_upload_run
from .smart_material_engine import already_added_keys, clip_key, material_date, material_key


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class QianchuanMaterialUploader:
    def __init__(self, qianchuan_client, material_library):
        self.qianchuan_client = qianchuan_client
        self.material_library = material_library

    def upload(self, payload: dict) -> dict:
        tasks = payload.get("tasks") or []
        if isinstance(tasks, list) and tasks:
            return self._upload_tasks(payload, tasks)
        return self._upload_one_target(payload)

    def _upload_tasks(self, payload: dict, tasks: list[dict]) -> dict:
        records = []
        task_results = []
        execution_id = payload.get("execution_id") or f"upload_exec_{uuid4().hex[:12]}"
        execution_started_at = now_str()
        base = {k: v for k, v in payload.items() if k != "tasks"}
        base["execution_id"] = execution_id
        base["execution_started_at"] = execution_started_at
        for index, task in enumerate(tasks, start=1):
            if not isinstance(task, dict):
                task_results.append({"index": index, "status": "failed", "error": "BAD_TASK", "message": "任务格式不是对象"})
                continue
            target_payload = {**base, **task}
            if not target_payload.get("materials"):
                target_payload["materials"] = payload.get("materials") or []
            result = self._upload_one_target(target_payload)
            result["index"] = index
            result["plan_id"] = target_payload.get("plan_id", "")
            result["plan_name"] = target_payload.get("plan_name", "")
            result["product_link"] = target_payload.get("product_link") or {}
            task_results.append(result)
            records.extend(result.get("records") or [])
        ok_statuses = {"success", "skipped"}
        status = "success" if records and all(x.get("status") in ok_statuses for x in records) else "failed"
        return {
            "status": status,
            "task_count": len(tasks),
            "record_count": len(records),
            "success_count": len([x for x in records if x.get("status") == "success"]),
            "skipped_count": len([x for x in records if x.get("status") == "skipped"]),
            "failed_count": len([x for x in records if x.get("status") not in ok_statuses]),
            "execution_id": execution_id,
            "execution_started_at": execution_started_at,
            "tasks": task_results,
            "records": records,
        }

    def _upload_one_target(self, payload: dict) -> dict:
        account_uuid = payload.get("account_uuid", "")
        plan_id = payload.get("plan_id", "")
        plan_name = payload.get("plan_name", "")
        product_link = payload.get("product_link") or {}
        if not product_link and any(payload.get(k) for k in ("product_id", "product_url", "product_name")):
            product_link = {
                "product_id": payload.get("product_id", ""),
                "product_url": payload.get("product_url", ""),
                "product_name": payload.get("product_name", ""),
            }
        product_id = product_link.get("product_id", "")
        materials = payload.get("materials") or []
        allow_duplicate = bool(payload.get("allow_duplicate"))
        execution_id = payload.get("execution_id") or f"upload_exec_{uuid4().hex[:12]}"
        execution_started_at = payload.get("execution_started_at") or now_str()
        records = []
        for material in materials:
            started_at = now_str()
            run = {
                "run_id": f"upload_{uuid4().hex[:12]}",
                "execution_id": execution_id,
                "execution_started_at": execution_started_at,
                "type": "upload_material",
                "status": "running",
                "account_uuid": account_uuid,
                "plan_id": plan_id,
                "plan_name": plan_name,
                "product_id": product_id,
                "product_name": product_link.get("product_name") or product_link.get("name") or "",
                "product_link": product_link,
                "material_id": material.get("material_id", ""),
                "file_path": material.get("file_path", ""),
                "file_name": material.get("file_name", material.get("qianchuan_material_id", "")),
                "material_name": material.get("material_name") or material.get("file_name") or material.get("name") or "",
                "material_date": material.get("material_date") or material_date(material),
                "clip_key": material.get("clip_key") or clip_key(material),
                "selection_category": material.get("selection_category", ""),
                "selected_reason": material.get("selected_reason", ""),
                "qianchuan_material_id": material.get("qianchuan_material_id") or material.get("material_id") or material.get("video_search_key") or "",
                "review_status": "",
                "verified_in_page": False,
                "verify": {},
                "started_at": started_at,
                "finished_at": "",
                "page_url": "",
                "api_url": "",
                "network_trace": "",
                "screenshot": "",
                "error": "",
                "message": "",
            }
            blocked_keys = already_added_keys(account_uuid, plan_id, product_id)
            if not allow_duplicate and (self.material_library.already_used(material, account_uuid, plan_id, product_id) or material_key(material) in blocked_keys):
                run.update({"status": "skipped", "finished_at": now_str(), "error": "DUPLICATE_UPLOAD_BLOCKED", "message": "该素材已上传到同一账号/计划/商品链接，已阻止重复上传"})
                records.append(append_upload_run(run))
                continue
            result = asyncio.run(self.qianchuan_client.upload_material_to_plan(account_uuid, plan_id, material, product_link))
            if result.get("ok"):
                data = result.get("data") or {}
                run.update(
                    {
                        "status": "success",
                        "qianchuan_material_id": data.get("qianchuan_material_id", ""),
                        "review_status": data.get("review_status", ""),
                        "verified_in_page": bool(data.get("verified_in_page")),
                        "verify": data.get("verify") or {},
                        "page_url": data.get("page_url", ""),
                        "network_trace": data.get("network_trace", ""),
                        "finished_at": now_str(),
                    }
                )
                self.material_library.mark_used(
                    material.get("material_id", ""),
                    {
                        "account_uuid": account_uuid,
                        "plan_id": plan_id,
                        "product_id": product_id,
                        "qianchuan_material_id": run["qianchuan_material_id"],
                        "uploaded_at": run["finished_at"],
                        "review_status": run["review_status"],
                        "verified_in_page": run["verified_in_page"],
                    },
                )
            else:
                data = result.get("data") or {}
                run.update(
                    {
                        "status": "failed",
                        "finished_at": now_str(),
                        "page_url": data.get("page_url", ""),
                        "network_trace": data.get("network_trace", ""),
                        "screenshot": data.get("screenshot", ""),
                        "verified_in_page": bool(data.get("verified_in_page")),
                        "verify": data.get("verify") or {},
                        "error": result.get("error", "UPLOAD_FAILED"),
                        "message": result.get("message", ""),
                    }
                )
            records.append(append_upload_run(run))
        return {"status": "success" if records and all(x.get("status") in {"success", "skipped"} for x in records) else "failed", "records": records}
