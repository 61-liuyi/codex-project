from __future__ import annotations

import logging
import shutil
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from .config_store import LOG_DIR, ensure_dirs


LOG_BUFFER: deque[dict[str, Any]] = deque(maxlen=1000)


class MemoryLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        LOG_BUFFER.appendleft(
            {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "level": record.levelname.lower(),
                "message": self.format(record),
            }
        )


def setup_logger() -> logging.Logger:
    ensure_dirs()
    logger = logging.getLogger("zhimao_qianchuan_console")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    file_handler = logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8")
    file_handler.setFormatter(formatter)

    memory_handler = MemoryLogHandler()
    memory_handler.setFormatter(logging.Formatter("%(message)s"))

    logger.addHandler(file_handler)
    logger.addHandler(memory_handler)
    return logger


logger = setup_logger()


def log_info(message: str) -> None:
    logger.info(message)


def log_success(message: str) -> None:
    logger.info(f"OK {message}")


def log_warning(message: str) -> None:
    logger.warning(message)


def log_error(message: str) -> None:
    logger.error(message)


def get_logs(limit: int = 200) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit or 200), 1000))
    return list(LOG_BUFFER)[:limit]


def clear_logs() -> None:
    LOG_BUFFER.clear()


def export_logs() -> dict[str, Any]:
    ensure_dirs()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    source = LOG_DIR / "app.log"
    target = LOG_DIR / f"app_log_export_{timestamp}.log"
    if source.exists():
        shutil.copy2(source, target)
    else:
        target.write_text("", encoding="utf-8")
    return {"path": str(target), "size": target.stat().st_size}


def mask_secret(value: str) -> str:
    text = str(value or "")
    if len(text) <= 12:
        return "***"
    return f"{text[:8]}***{text[-4:]}"
