from __future__ import annotations

import asyncio
from datetime import datetime
from uuid import uuid4

from .config_store import append_record, fail, read_json, write_json
from .logger import log_info


class ReportService:
    def __init__(self, account_service, qianchuan_client, feishu_service):
        self.account_service = account_service
        self.qianchuan_client = qianchuan_client
        self.feishu_service = feishu_service

    def get_config(self) -> dict:
        return read_json("report_config.json", {})

    def save_config(self, config: dict) -> dict:
        base = self.get_config()
        base.update(config or {})
        write_json("report_config.json", base)
        return base

    def preview(self, payload: dict | None = None) -> dict:
        return fail("预览流程已停用，请执行真实日报发送", "PREVIEW_DISABLED")

    def run_once(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        config = self.get_config()
        if isinstance(payload.get("config"), dict):
            config.update(payload["config"])
        targets = self.feishu_service.resolve_targets(config.get("feishu_target_ids"), purpose="report")
        accounts = self._selected_accounts(config)
        run = {
            "run_id": f"report_{uuid4().hex[:12]}",
            "type": "report",
            "status": "running",
            "started_at": started_at,
            "finished_at": "",
            "account_uuids": [x.get("uuid") for x in accounts],
            "feishu_target_ids": [x.get("id") for x in targets],
            "message": "",
            "account_results": [],
            "error": "",
        }
        if not targets:
            return self._finish(run, "failed", "未配置可用飞书日报接收目标")
        if not accounts:
            return self._finish(run, "failed", "未选择任何千川账号")

        account_results = []
        for account in accounts:
            account_uuid = account.get("uuid")
            login = asyncio.run(self.qianchuan_client.check_login(account_uuid))
            if not login.get("ok"):
                account_results.append({"account": account, "ok": False, "stage": "login", "result": login})
                continue
            summary_yesterday = asyncio.run(self.qianchuan_client.fetch_account_summary(account_uuid, "yesterday"))
            summary_7d = asyncio.run(self.qianchuan_client.fetch_account_summary(account_uuid, "7d"))
            summary_30d = asyncio.run(self.qianchuan_client.fetch_account_summary(account_uuid, "30d"))
            plans = asyncio.run(self.qianchuan_client.fetch_plan_list(account_uuid))
            materials = asyncio.run(self.qianchuan_client.fetch_material_rank(account_uuid, "yesterday"))
            account_results.append(
                {
                    "account": account,
                    "ok": all(x.get("ok") for x in [summary_yesterday, summary_7d, summary_30d, plans, materials]),
                    "summary_yesterday": summary_yesterday,
                    "summary_7d": summary_7d,
                    "summary_30d": summary_30d,
                    "plans": plans,
                    "materials": materials,
                }
            )
        message = self._build_message(config, account_results)
        run["message"] = message
        run["account_results"] = account_results
        errors = []
        for target in targets:
            res = self.feishu_service.send_text(target, message)
            if not res.get("ok"):
                errors.append(res.get("message") or res.get("error"))
        if errors:
            return self._finish(run, "failed", "; ".join(errors))
        return self._finish(run, "success", "")

    def list_runs(self, limit: int = 50) -> list[dict]:
        return read_json("report_runs.json", [])[: max(1, min(int(limit or 50), 500))]

    def clear_runs(self) -> None:
        write_json("report_runs.json", [])

    def _finish(self, run: dict, status: str, error: str) -> dict:
        run["status"] = status
        run["error"] = error
        run["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        append_record("report_runs.json", run)
        log_info(f"日报运行完成: {status} {error}")
        return run

    def _selected_accounts(self, config: dict) -> list[dict]:
        selected = set(config.get("account_uuids") or [])
        accounts = self.account_service.list_accounts()
        if not selected:
            return accounts
        return [x for x in accounts if x.get("uuid") in selected]

    def _build_message(self, config: dict, account_results: list[dict]) -> str:
        date_text = datetime.now().strftime("%Y-%m-%d")
        lines = [f"【智贸千川控制台｜千川日报】{date_text}", ""]
        for item in account_results:
            account = item.get("account") or {}
            lines.append(f"账号：{account.get('name')}（{account.get('uuid')}）")
            if not item.get("ok"):
                failed = [v for k, v in item.items() if isinstance(v, dict) and not v.get("ok")]
                for result in failed:
                    lines.append(f"- 失败：{result.get('error')} {result.get('message')}")
                lines.append("")
                continue
            lines.append(f"- 昨日数据：{item.get('summary_yesterday', {}).get('data')}")
            lines.append(f"- 近7天数据：{item.get('summary_7d', {}).get('data')}")
            lines.append(f"- 近30天数据：{item.get('summary_30d', {}).get('data')}")
            lines.append(f"- 计划数量：{len(item.get('plans', {}).get('data') or [])}")
            lines.append(f"- 素材排行数量：{len(item.get('materials', {}).get('data', {}).get('rows') or [])}")
            lines.append("")
        return "\n".join(lines)
