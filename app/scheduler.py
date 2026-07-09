from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

from .config_store import read_json, write_json
from .logger import log_error, log_info


def parse_dt(value: str) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(value[:19], fmt)
        except Exception:
            pass
    return None


class AppScheduler:
    def __init__(self, report_service, alert_service, smart_material_service):
        self.report_service = report_service
        self.alert_service = alert_service
        self.smart_material_service = smart_material_service
        self._running = False
        self._thread: threading.Thread | None = None
        self._last_loop_at = ""

    def start(self, confirmed: bool = False) -> dict:
        if self._running:
            return self.status()
        if not confirmed:
            return {"ok": False, "error": "CONFIRM_REQUIRED", "message": "真实启动调度器需要二次确认", "status": self.status()}
        check = self.preflight_check()
        if not check.get("ok"):
            return check
        self._running = True
        self._thread = threading.Thread(target=self.run_loop, daemon=True)
        self._thread.start()
        state = read_json("app_state.json", {})
        state["scheduler_running"] = True
        write_json("app_state.json", state)
        smart_config = self.smart_material_service.get_config()
        automation = smart_config.get("automation") or {}
        if smart_config.get("enabled") and automation.get("mode") == "interval_loop" and automation.get("run_immediately_on_start", True):
            smart_config["last_add_at"] = ""
            automation["scheduler_started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            smart_config["automation"] = automation
            self.smart_material_service.save_config(smart_config)
        link_sync = smart_config.get("product_link_material_sync") or {}
        if link_sync.get("enabled") and link_sync.get("run_immediately_on_start", True):
            link_sync["last_run_at"] = ""
            link_sync["scheduler_started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            smart_config["product_link_material_sync"] = link_sync
            self.smart_material_service.save_config(smart_config)
        log_info("后台调度器已启动")
        return self.status()

    def stop(self) -> dict:
        self._running = False
        state = read_json("app_state.json", {})
        state["scheduler_running"] = False
        write_json("app_state.json", state)
        log_info("后台调度器已停止")
        return self.status()

    def status(self) -> dict:
        return {
            "running": self._running,
            "thread_alive": bool(self._thread and self._thread.is_alive()),
            "last_loop_at": self._last_loop_at,
            "loop_interval_seconds": 30,
            "next_report_at": self._next_report_at(),
            "next_alert_at": self._next_interval_at("alert_config.json", "last_checked_at", "check_interval_minutes", 10),
            "next_smart_material_at": self._next_smart_at("last_add_at", "add_interval_minutes", 60),
            "next_review_check_at": self._next_smart_at("last_review_check_at", "review_check_interval_minutes", 10),
            "next_cleanup_at": self._next_cleanup_at(),
            "next_product_link_sync_at": self._next_product_link_sync_at(),
            "smart_automation": (self.smart_material_service.get_config().get("automation") or {}),
        }

    def preflight_check(self) -> dict:
        errors = []
        report_config = self.report_service.get_config()
        alert_config = self.alert_service.get_config()
        smart_config = self.smart_material_service.get_config()
        if report_config.get("enabled") and not report_config.get("feishu_target_ids"):
            errors.append("日报已启用但未选择飞书接收目标")
        if alert_config.get("enabled") and not alert_config.get("feishu_target_ids"):
            errors.append("预警已启用但未选择飞书接收目标")
        auto_review_cleanup = smart_config.get("auto_review_cleanup") or {}
        link_sync = smart_config.get("product_link_material_sync") or {}
        automation = smart_config.get("automation") or {}
        automation_mode = automation.get("mode") or ("interval_loop" if smart_config.get("enabled") else "manual_only")
        if smart_config.get("enabled") and automation_mode != "manual_only":
            if not smart_config.get("account_uuid"):
                errors.append("智能上素材已启用但未选择千川账号")
            plan_scope = smart_config.get("plan_scope") or {}
            scoped_plan_ids = [str(x) for x in plan_scope.get("plan_ids") or [] if str(x)]
            if not smart_config.get("plan_id") and not scoped_plan_ids:
                errors.append("智能上素材已启用但未配置计划 ID")
            if automation_mode == "scheduled_once" and not parse_dt(automation.get("scheduled_at", "")):
                errors.append("定时执行一次已启用但未设置有效执行时间")
        if auto_review_cleanup.get("enabled"):
            if not (auto_review_cleanup.get("account_uuid") or smart_config.get("account_uuid")):
                errors.append("不过审自动清理已开启但未选择千川账号")
            cleanup_plan_ids = [str(x) for x in auto_review_cleanup.get("plan_ids") or [] if str(x)]
            if not cleanup_plan_ids:
                errors.append("不过审自动清理已开启但未选择计划")
        if link_sync.get("enabled"):
            if not (link_sync.get("account_uuid") or smart_config.get("account_uuid")):
                errors.append("商品入口素材同步已开启但未选择千川账号")
            sync_plan_ids = [str(x) for x in link_sync.get("plan_ids") or (smart_config.get("plan_scope") or {}).get("plan_ids") or [] if str(x)]
            sync_product_ids = [str(x) for x in link_sync.get("product_ids") or (smart_config.get("upload_scope") or {}).get("product_ids") or [] if str(x)]
            sync_link_keys = [str(x) for x in link_sync.get("product_link_keys") or (smart_config.get("upload_scope") or {}).get("product_link_keys") or [] if str(x)]
            if not sync_plan_ids:
                errors.append("商品入口素材同步已开启但未选择计划")
            if max(len(set(sync_product_ids)), len(set(sync_link_keys))) < 2:
                errors.append("商品入口素材同步至少需要选择 2 个商品入口")
        if errors:
            return {"ok": False, "error": "SCHEDULER_PREFLIGHT_FAILED", "message": "调度器启动前检查失败", "data": {"errors": errors}}
        return {"ok": True, "data": {"errors": []}, "message": "调度器启动前检查通过", "error": ""}

    def run_loop(self) -> None:
        while self._running:
            self._last_loop_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                self._tick_report()
                self._tick_alert()
                self._tick_smart_material()
            except Exception as exc:
                log_error(f"调度器循环异常: {exc}")
            time.sleep(30)

    def _tick_report(self) -> None:
        config = self.report_service.get_config()
        if not config.get("enabled"):
            return
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        if config.get("last_sent_date") == today:
            return
        hhmm = config.get("report_time") or "09:30"
        if now.strftime("%H:%M") >= hhmm:
            self.report_service.run_once()
            config["last_sent_date"] = today
            self.report_service.save_config(config)

    def _tick_alert(self) -> None:
        config = self.alert_service.get_config()
        if not config.get("enabled"):
            return
        interval = int(config.get("check_interval_minutes") or 10)
        last = parse_dt(config.get("last_checked_at", ""))
        if last and datetime.now() - last < timedelta(minutes=interval):
            return
        self.alert_service.run_once()
        config["last_checked_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.alert_service.save_config(config)

    def _tick_smart_material(self) -> None:
        config = self.smart_material_service.get_config()
        cleanup = config.get("cleanup") or {}
        auto_review_cleanup = config.get("auto_review_cleanup") or {}
        link_sync = config.get("product_link_material_sync") or {}
        automation = config.get("automation") or {}
        automation_mode = automation.get("mode") or ("interval_loop" if config.get("enabled") else "manual_only")
        auto_upload_enabled = bool(config.get("enabled") and automation_mode != "manual_only")
        link_sync_enabled = bool(link_sync.get("enabled"))
        if not auto_upload_enabled and not auto_review_cleanup.get("enabled") and not cleanup.get("cleanup_enabled", False) and not link_sync_enabled:
            return
        strategy = config.get("strategy") or {}
        now = datetime.now()
        add_interval = int(strategy.get("add_interval_minutes") or 60)
        review_interval = int(strategy.get("review_check_interval_minutes") or 10)
        cleanup_interval = int(cleanup.get("cleanup_interval_hours") or 24)

        if auto_upload_enabled:
            should_run = False
            if automation_mode == "scheduled_once":
                scheduled_at = parse_dt(automation.get("scheduled_at", ""))
                should_run = bool(scheduled_at and now >= scheduled_at and not automation.get("completed_at"))
            else:
                last_add = parse_dt(config.get("last_add_at", ""))
                should_run = not last_add or now - last_add >= timedelta(minutes=add_interval)
            if should_run:
                result = self.smart_material_service.run_once({"config": config, "scheduler_mode": automation_mode})
                status = result.get("status") or ("success" if result.get("ok") else "failed")
                finished_at = now.strftime("%Y-%m-%d %H:%M:%S")
                config["last_add_at"] = finished_at
                automation["last_run_at"] = finished_at
                automation["last_run_status"] = status
                if automation_mode == "scheduled_once":
                    automation["completed_at"] = finished_at
                    config["enabled"] = False
                log_info(f"智能上素材自动任务已执行: mode={automation_mode}, status={status}")

        if auto_review_cleanup.get("enabled"):
            review_interval = int(auto_review_cleanup.get("review_check_interval_minutes") or review_interval)
            last_review = parse_dt(config.get("last_review_check_at", ""))
            if not last_review or now - last_review >= timedelta(minutes=review_interval):
                self.smart_material_service.check_review_once({"config": config, "auto_review_cleanup": auto_review_cleanup})
                config["last_review_check_at"] = now.strftime("%Y-%m-%d %H:%M:%S")

        if cleanup.get("cleanup_enabled", False):
            last_cleanup = parse_dt(config.get("last_cleanup_at", ""))
            if not last_cleanup or now - last_cleanup >= timedelta(hours=cleanup_interval):
                self.smart_material_service.cleanup_once({"cleanup": cleanup})
                config["last_cleanup_at"] = now.strftime("%Y-%m-%d %H:%M:%S")

        if link_sync_enabled:
            sync_interval = int(link_sync.get("interval_minutes") or add_interval or 60)
            last_sync = parse_dt(link_sync.get("last_run_at", ""))
            if not last_sync or now - last_sync >= timedelta(minutes=sync_interval):
                result = self.smart_material_service.run_product_link_material_sync({"config": config, "scheduler_mode": "interval_loop"})
                finished_at = now.strftime("%Y-%m-%d %H:%M:%S")
                link_sync["last_run_at"] = finished_at
                link_sync["last_run_status"] = result.get("status") or ("success" if result.get("ok") else "failed")
                config["product_link_material_sync"] = link_sync
                log_info(f"商品入口素材同步自动任务已执行: status={link_sync['last_run_status']}")

        self.smart_material_service.save_config(config)

    def _next_report_at(self) -> str:
        config = self.report_service.get_config()
        if not config.get("enabled"):
            return ""
        now = datetime.now()
        hhmm = config.get("report_time") or "09:30"
        hour, minute = [int(x) for x in hhmm.split(":", 1)]
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now or config.get("last_sent_date") == now.strftime("%Y-%m-%d"):
            candidate += timedelta(days=1)
        return candidate.strftime("%Y-%m-%d %H:%M:%S")

    def _next_interval_at(self, filename: str, last_key: str, interval_key: str, default_minutes: int) -> str:
        config = read_json(filename, {})
        if not config.get("enabled"):
            return ""
        interval = int(config.get(interval_key) or default_minutes)
        last = parse_dt(config.get(last_key, ""))
        candidate = (last or datetime.now()) + timedelta(minutes=interval)
        if not last:
            candidate = datetime.now()
        return candidate.strftime("%Y-%m-%d %H:%M:%S")

    def _next_smart_at(self, last_key: str, interval_key: str, default_minutes: int) -> str:
        config = self.smart_material_service.get_config()
        auto_review_cleanup = config.get("auto_review_cleanup") or {}
        if last_key == "last_review_check_at":
            if not auto_review_cleanup.get("enabled"):
                return ""
        elif not config.get("enabled"):
            return ""
        automation = config.get("automation") or {}
        automation_mode = automation.get("mode") or ("interval_loop" if config.get("enabled") else "manual_only")
        if last_key == "last_add_at":
            if automation_mode == "manual_only":
                return ""
            if automation_mode == "scheduled_once":
                if automation.get("completed_at"):
                    return ""
                scheduled = parse_dt(automation.get("scheduled_at", ""))
                return scheduled.strftime("%Y-%m-%d %H:%M:%S") if scheduled else ""
        strategy = config.get("strategy") or {}
        interval = int((auto_review_cleanup.get(interval_key) if last_key == "last_review_check_at" else None) or strategy.get(interval_key) or default_minutes)
        last = parse_dt(config.get(last_key, ""))
        candidate = (last or datetime.now()) + timedelta(minutes=interval)
        if not last:
            candidate = datetime.now()
        return candidate.strftime("%Y-%m-%d %H:%M:%S")

    def _next_cleanup_at(self) -> str:
        config = self.smart_material_service.get_config()
        cleanup = config.get("cleanup") or {}
        if not cleanup.get("cleanup_enabled", False):
            return ""
        interval = int(cleanup.get("cleanup_interval_hours") or 24)
        last = parse_dt(config.get("last_cleanup_at", ""))
        candidate = (last or datetime.now()) + timedelta(hours=interval)
        if not last:
            candidate = datetime.now()
        return candidate.strftime("%Y-%m-%d %H:%M:%S")

    def _next_product_link_sync_at(self) -> str:
        config = self.smart_material_service.get_config()
        link_sync = config.get("product_link_material_sync") or {}
        if not link_sync.get("enabled"):
            return ""
        interval = int(link_sync.get("interval_minutes") or (config.get("strategy") or {}).get("add_interval_minutes") or 60)
        last = parse_dt(link_sync.get("last_run_at", ""))
        candidate = (last or datetime.now()) + timedelta(minutes=interval)
        if not last:
            candidate = datetime.now()
        return candidate.strftime("%Y-%m-%d %H:%M:%S")
