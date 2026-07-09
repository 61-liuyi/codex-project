from __future__ import annotations

from datetime import datetime

from .feishu_config_service import FeishuConfigService
from .feishu_message_service import FeishuMessageService
from .logger import log_info


class FeishuService:
    """Compatibility facade for reports, alerts and the Eel API."""

    def __init__(self):
        self.config_service = FeishuConfigService()
        self.message_service = FeishuMessageService(self.config_service)

    def get_config(self) -> dict:
        return self.config_service.get_config()

    def get_config_masked(self) -> dict:
        return self.config_service.masked_config()

    def save_config(self, config: dict) -> dict:
        saved = self.config_service.save_config(config or {})
        log_info("飞书配置已保存，敏感字段只做本地保存和脱敏展示")
        return saved

    def resolve_targets(self, target_ids: list[str] | None = None, purpose: str = "default") -> list[dict]:
        return self.message_service.resolve_targets(target_ids, purpose)

    def send_text(self, target: dict, text: str) -> dict:
        return self.message_service.send_target(target, text, usage="system")

    def test_target(self, target: dict) -> dict:
        text = "\n".join(
            [
                "【智贸千川控制台｜系统通知】",
                "飞书主动消息发送测试",
                f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                "发送方式：message/create（webhook 目标除外）",
            ]
        )
        return self.message_service.send_target(target or {}, text, usage="system")

    def send_report_message(self, target_ids: list[str] | None, report_text: str) -> dict:
        return self.message_service.send_report_message(target_ids, report_text)

    def send_alert_message(self, target_ids: list[str] | None, alert_text: str) -> dict:
        return self.message_service.send_alert_message(target_ids, alert_text)

    def send_material_notice(self, target_ids: list[str] | None, notice_text: str) -> dict:
        return self.message_service.send_material_notice(target_ids, notice_text)

    def send_system_notice(self, target_ids: list[str] | None, notice_text: str) -> dict:
        return self.message_service.send_system_notice(target_ids, notice_text)
