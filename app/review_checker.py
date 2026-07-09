from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import uuid4

from .config_store import append_record
from .smart_material_engine import (
    APP_NAME,
    is_failed_material,
    material_key,
    material_was_uploaded_today,
    product_id_of,
    status_text,
    today_str,
    SmartMaterialEngine,
)


class ReviewChecker:
    def __init__(self, qianchuan_client, material_library, feishu_service=None):
        self.qianchuan_client = qianchuan_client
        self.material_library = material_library
        self.feishu_service = feishu_service
        self.engine = SmartMaterialEngine()

    def check_once(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        account_uuid = payload.get("account_uuid") or (payload.get("config") or {}).get("account_uuid")
        plan_id = payload.get("plan_id") or (payload.get("config") or {}).get("plan_id", "")
        if not account_uuid:
            return {"status": "failed", "checked_at": self._now(), "error": "ACCOUNT_REQUIRED", "message": "未选择千川账号，无法真实检查审核状态"}
        if not plan_id:
            return {"status": "failed", "checked_at": self._now(), "error": "PLAN_REQUIRED", "message": "未提供计划 ID，无法真实检查审核状态"}
        materials = asyncio.run(self.qianchuan_client.fetch_plan_materials(account_uuid, plan_id))
        if not materials.get("ok"):
            return {"status": "failed", "checked_at": self._now(), "error": materials.get("error"), "message": materials.get("message"), "data": materials.get("data")}
        current_materials = materials.get("data") or []
        product_ids = {str(x) for x in payload.get("product_ids") or [] if str(x)}
        if product_ids:
            current_materials = [x for x in current_materials if str(x.get("product_id") or "") in product_ids]
        failed = [x for x in current_materials if is_failed_material(x)]
        config = payload.get("config") or {}
        product_links = self._product_links(account_uuid, plan_id)
        replacement_records = []
        delete_records = []
        attention_records = []
        checked_at = self._now()

        for item in failed:
            product_link = self._match_product_link(item, product_links)
            product_id = product_id_of(product_link) or item.get("product_id", "")
            old_or_new = "new_today" if material_was_uploaded_today(account_uuid, plan_id, material_key(item), product_id) else "old"
            delete_record = self._delete_failed_material(account_uuid, plan_id, item, product_link, old_or_new)
            delete_records.append(delete_record)

            if old_or_new != "new_today":
                continue

            replacement = self.engine.replacement_for_failed(item, account_uuid, plan_id, product_link, config, current_materials)
            if not replacement:
                notice = self._notice_no_replacement(account_uuid, plan_id, item, product_link, config)
                attention_records.append(notice)
                continue

            upload_record = self._upload_replacement(account_uuid, plan_id, replacement, product_link, item)
            replacement_records.append(upload_record)

        status = "success" if not any((x.get("status") == "failed") for x in [*delete_records, *replacement_records]) else "partial_failed"
        return {
            "status": status,
            "checked_at": checked_at,
            "account_uuid": account_uuid,
            "plan_id": plan_id,
            "failed_materials": failed,
            "delete_records": delete_records,
            "replacement_records": replacement_records,
            "attention_records": attention_records,
            "message": f"检查完成：未过审 {len(failed)} 条，删除 {len(delete_records)} 条，替补 {len(replacement_records)} 条，通知 {len(attention_records)} 条",
        }

    def _product_links(self, account_uuid: str, plan_id: str) -> list[dict]:
        try:
            result = asyncio.run(self.qianchuan_client.fetch_plan_product_links(account_uuid, plan_id))
            if result.get("ok") and isinstance(result.get("data"), list):
                return result.get("data") or []
        except Exception:
            pass
        return []

    def _match_product_link(self, item: dict, product_links: list[dict]) -> dict:
        product_id = str(item.get("product_id") or "")
        if product_id:
            for link in product_links:
                if str(link.get("product_id") or link.get("id") or "") == product_id:
                    return link
        if len(product_links) == 1:
            return product_links[0]
        return {"product_id": product_id, "product_name": item.get("product_name", ""), "source": "failed_material_row"}

    def _delete_failed_material(self, account_uuid: str, plan_id: str, item: dict, product_link: dict, old_or_new: str) -> dict:
        started_at = self._now()
        material_id = material_key(item)
        result = asyncio.run(self.qianchuan_client.remove_material_from_plan(account_uuid, plan_id, material_id))
        record = {
            "run_id": f"review_delete_{uuid4().hex[:12]}",
            "type": "review_material_delete",
            "source": APP_NAME,
            "status": "success" if result.get("ok") else "failed",
            "account_uuid": account_uuid,
            "plan_id": plan_id,
            "product_id": product_id_of(product_link),
            "material_id": material_id,
            "material_name": item.get("material_name", ""),
            "review_status": status_text(item),
            "age_type": old_or_new,
            "started_at": started_at,
            "finished_at": self._now(),
            "message": "老素材未过审，仅删除绑定" if old_or_new == "old" else "当天新素材未过审，先删除再查找替补",
            "error": "" if result.get("ok") else result.get("message") or result.get("error") or "REMOVE_FAILED",
            "result": result,
        }
        append_record("material_runs.json", record)
        return record

    def _upload_replacement(self, account_uuid: str, plan_id: str, replacement: dict, product_link: dict, failed_item: dict) -> dict:
        started_at = self._now()
        result = asyncio.run(self.qianchuan_client.upload_material_to_plan(account_uuid, plan_id, replacement, product_link))
        data = result.get("data") or {}
        record = {
            "run_id": f"review_replace_{uuid4().hex[:12]}",
            "type": "review_material_replace",
            "source": APP_NAME,
            "status": "success" if result.get("ok") else "failed",
            "account_uuid": account_uuid,
            "plan_id": plan_id,
            "product_id": product_id_of(product_link),
            "failed_material_id": material_key(failed_item),
            "material_id": replacement.get("material_id") or replacement.get("qianchuan_material_id") or replacement.get("video_id") or "",
            "qianchuan_material_id": data.get("qianchuan_material_id") or replacement.get("qianchuan_material_id") or replacement.get("material_id") or "",
            "material_name": replacement.get("material_name") or replacement.get("file_name") or replacement.get("name") or "",
            "started_at": started_at,
            "finished_at": self._now(),
            "message": "已按同剪辑同日期替补素材",
            "error": "" if result.get("ok") else result.get("message") or result.get("error") or "REPLACEMENT_UPLOAD_FAILED",
            "result": result,
        }
        if result.get("ok"):
            self.material_library.mark_used(
                replacement.get("material_id") or replacement.get("qianchuan_material_id") or "",
                {
                    "account_uuid": account_uuid,
                    "plan_id": plan_id,
                    "product_id": product_id_of(product_link),
                    "qianchuan_material_id": record["qianchuan_material_id"],
                    "uploaded_at": record["finished_at"],
                    "review_status": data.get("review_status", ""),
                    "replacement_for": material_key(failed_item),
                },
            )
        append_record("material_runs.json", record)
        return record

    def _notice_no_replacement(self, account_uuid: str, plan_id: str, item: dict, product_link: dict, config: dict) -> dict:
        text = "\n".join(
            [
                "【智贸千川控制台｜素材预警】",
                "当天新加入素材未过审，且未找到同剪辑同日期可用替补素材。",
                f"账号：{account_uuid}",
                f"计划ID：{plan_id}",
                f"商品ID：{product_id_of(product_link) or '-'}",
                f"素材：{item.get('material_name') or material_key(item)}",
                f"素材ID：{material_key(item)}",
                f"状态：{status_text(item)}",
                f"时间：{self._now()}",
            ]
        )
        result = {"ok": False, "message": "未配置飞书服务，无法发送通知"}
        if self.feishu_service:
            result = self.feishu_service.send_material_notice(config.get("feishu_target_ids"), text)
        record = {
            "run_id": f"review_notice_{uuid4().hex[:12]}",
            "type": "review_material_notice",
            "source": APP_NAME,
            "status": "success" if result.get("ok") else "failed",
            "account_uuid": account_uuid,
            "plan_id": plan_id,
            "product_id": product_id_of(product_link),
            "material_id": material_key(item),
            "started_at": self._now(),
            "finished_at": self._now(),
            "message": "无可用替补素材，已尝试飞书通知",
            "error": "" if result.get("ok") else result.get("message") or result.get("error") or "",
            "result": result,
        }
        append_record("material_runs.json", record)
        return record

    def _now(self) -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
