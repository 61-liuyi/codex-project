from __future__ import annotations

import asyncio
from datetime import datetime


class CleanupService:
    def __init__(self, qianchuan_client):
        self.qianchuan_client = qianchuan_client

    def run_once(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        account_uuid = payload.get("account_uuid") or (payload.get("config") or {}).get("account_uuid")
        plan_id = payload.get("plan_id") or (payload.get("config") or {}).get("plan_id", "")
        cleanup = payload.get("cleanup") or (payload.get("config") or {}).get("cleanup") or {}
        if not account_uuid:
            return {"status": "failed", "checked_at": self._now(), "error": "ACCOUNT_REQUIRED", "message": "未选择千川账号，无法真实清理低消耗素材"}
        if not plan_id:
            return {"status": "failed", "checked_at": self._now(), "error": "PLAN_REQUIRED", "message": "未提供计划 ID，无法真实清理低消耗素材"}
        materials = asyncio.run(self.qianchuan_client.fetch_plan_materials(account_uuid, plan_id))
        if not materials.get("ok"):
            return {"status": "failed", "checked_at": self._now(), "error": materials.get("error"), "message": materials.get("message"), "data": materials.get("data")}
        candidates = self._find_candidates(materials.get("data") or [], cleanup)
        removed = []
        errors = []
        for item in candidates:
            res = asyncio.run(self.qianchuan_client.remove_material_from_plan(account_uuid, plan_id, item.get("material_id", "")))
            if res.get("ok"):
                removed.append(res.get("data", res))
            else:
                errors.append(res)
        return {
            "status": "success" if not errors else "failed",
            "checked_at": self._now(),
            "delete_binding_only": cleanup.get("delete_binding_only", True),
            "candidates": candidates,
            "removed": removed,
            "errors": errors,
        }

    def _find_candidates(self, materials: list[dict], cleanup: dict) -> list[dict]:
        threshold = float(cleanup.get("low_spend_threshold") or 10)
        candidates = []
        for item in materials:
            text = item.get("raw_text", "")
            if "低消耗" in text or f"<{threshold}" in text:
                candidates.append({"material_id": item.get("material_id"), "material_name": text[:60], "reason": f"页面标记低消耗或低于阈值 {threshold}"})
        return candidates

    def _now(self) -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
