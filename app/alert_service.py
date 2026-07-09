from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from uuid import uuid4

from .alert_rule_engine import AlertRuleEngine
from .config_store import append_record, fail, read_json, write_json
from .logger import log_info


class AlertService:
    def __init__(self, account_service, feishu_service, qianchuan_client):
        self.account_service = account_service
        self.feishu_service = feishu_service
        self.qianchuan_client = qianchuan_client
        self.engine = AlertRuleEngine()

    def get_config(self) -> dict:
        return read_json("alert_config.json", {})

    def save_config(self, config: dict) -> dict:
        base = self.get_config()
        base.update(config or {})
        write_json("alert_config.json", base)
        return base

    def preview(self, payload: dict | None = None) -> dict:
        return fail("预览流程已停用，请执行真实预警检测", "PREVIEW_DISABLED")

    def run_once(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        config = self.get_config()
        if isinstance(payload.get("config"), dict):
            config.update(payload["config"])
        targets = self.feishu_service.resolve_targets(config.get("feishu_target_ids"), purpose="alert")
        if not targets:
            record = self._record_config_failure("未配置可用飞书预警接收目标", "FEISHU_TARGET_REQUIRED")
            return {"status": "failed", "alerts": [record], "error": record["error"]}
        selected = set(config.get("account_uuids") or [])
        accounts = [x for x in self.account_service.list_accounts() if not selected or x.get("uuid") in selected]
        if not accounts:
            record = self._record_config_failure("未选择任何千川账号", "ACCOUNT_REQUIRED")
            return {"status": "failed", "alerts": [record], "error": record["error"]}

        records = []
        for account in accounts:
            account_uuid = account.get("uuid")
            login = asyncio.run(self.qianchuan_client.check_login(account_uuid))
            if not login.get("ok"):
                records.append(self._record_data_failure(account, login))
                continue
            summary = asyncio.run(self.qianchuan_client.fetch_account_summary(account_uuid, "today"))
            if not summary.get("ok"):
                records.append(self._record_data_failure(account, summary))
                continue
            metrics = summary.get("data") or {}
            hits = self.engine.evaluate(metrics, config.get("rules") or [])
            for item in hits:
                rule = item["rule"]
                record = {
                    "run_id": f"alert_{uuid4().hex[:12]}",
                    "type": "alert",
                    "status": "pending",
                    "rule_id": rule.get("id"),
                    "rule_name": rule.get("name"),
                    "account_uuid": account_uuid,
                    "object_type": rule.get("scope"),
                    "object_id": account_uuid,
                    "object_name": account.get("name"),
                    "metrics": metrics,
                    "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "cooldown_skipped": False,
                    "error": "",
                }
                if self._cooldown_hit(config, record):
                    record["status"] = "skipped"
                    record["cooldown_skipped"] = True
                else:
                    text = self._build_message(record)
                    errors = []
                    for target in targets:
                        res = self.feishu_service.send_text(target, text)
                        if not res.get("ok"):
                            errors.append(res.get("message") or res.get("error"))
                    if errors:
                        record["status"] = "failed"
                        record["error"] = "; ".join(errors)
                    else:
                        record["status"] = "sent"
                        self._mark_cooldown(config, record, rule)
                append_record("alert_runs.json", record)
                records.append(record)
        log_info(f"预警检测完成: {len(records)} 条")
        return {"status": "success" if all(x.get("status") in {"sent", "skipped"} for x in records) else "failed", "alerts": records}

    def list_runs(self, limit: int = 50) -> list[dict]:
        return read_json("alert_runs.json", [])[: max(1, min(int(limit or 50), 500))]

    def clear_runs(self) -> None:
        write_json("alert_runs.json", [])

    def _record_config_failure(self, message: str, error: str) -> dict:
        record = {"run_id": f"alert_{uuid4().hex[:12]}", "type": "alert", "status": "failed", "rule_name": "配置检查失败", "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "error": f"{error}: {message}"}
        append_record("alert_runs.json", record)
        return record

    def _record_data_failure(self, account: dict, result: dict) -> dict:
        record = {
            "run_id": f"alert_{uuid4().hex[:12]}",
            "type": "alert",
            "status": "failed",
            "rule_name": "数据拉取失败",
            "account_uuid": account.get("uuid", ""),
            "object_type": "data_fetch",
            "object_name": account.get("name", ""),
            "metrics": {},
            "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "cooldown_skipped": False,
            "error": f"{result.get('error')}: {result.get('message')}",
        }
        append_record("alert_runs.json", record)
        return record

    def _object_key(self, record: dict) -> str:
        return f"{record.get('rule_id')}:{record.get('account_uuid')}:{record.get('object_type')}:{record.get('object_id')}"

    def _cooldown_hit(self, config: dict, record: dict) -> bool:
        key = self._object_key(record)
        rule = next((x for x in config.get("rules", []) if x.get("id") == record.get("rule_id")), {})
        minutes = int(rule.get("cooldown_minutes") or 0)
        if minutes <= 0:
            return False
        for item in config.get("cooldowns") or []:
            if item.get("object_key") != key:
                continue
            try:
                last = datetime.strptime(item.get("last_sent_at"), "%Y-%m-%d %H:%M:%S")
                return datetime.now() - last < timedelta(minutes=minutes)
            except Exception:
                return False
        return False

    def _mark_cooldown(self, config: dict, record: dict, rule: dict) -> None:
        key = self._object_key(record)
        cooldowns = [x for x in config.get("cooldowns", []) if x.get("object_key") != key]
        cooldowns.append({"rule_id": rule.get("id"), "object_key": key, "last_sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        config["cooldowns"] = cooldowns
        write_json("alert_config.json", config)

    def _build_message(self, record: dict) -> str:
        return "\n".join(
            [
                f"【智贸千川控制台｜千川预警】{record.get('rule_name')}",
                "",
                f"账号：{record.get('object_name')}",
                f"指标：{record.get('metrics')}",
                f"检测时间：{record.get('sent_at')}",
                "",
                "建议操作：检查素材衰退、出价、ROI 设置和计划状态。",
            ]
        )
