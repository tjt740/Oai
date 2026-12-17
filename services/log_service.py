from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.config import DATA_DIR
from utils.log import logger
from utils.timezone import beijing_now_str

LOG_TYPE_ACCOUNT = "account"


class LogService:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    @staticmethod
    def _legacy_id(raw_line: str, line_number: int) -> str:
        payload = f"{line_number}:{raw_line}".encode("utf-8", errors="ignore")
        return hashlib.sha1(payload).hexdigest()[:24]

    def _parse_line(self, raw_line: str, line_number: int) -> dict[str, Any] | None:
        try:
            item = json.loads(raw_line)
        except Exception:
            return None
        if not isinstance(item, dict):
            return None
        parsed = dict(item)
        parsed["id"] = str(parsed.get("id") or self._legacy_id(raw_line, line_number))
        return parsed

    @staticmethod
    def _serialize_item(item: dict[str, Any]) -> str:
        return json.dumps(item, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _timestamp(item: dict[str, Any]) -> float | None:
        text = str(item.get("time") or "").strip()
        if not text:
            return None
        normalized = text.replace("T", " ")[:19]
        candidates = (
            (normalized[:19], "%Y-%m-%d %H:%M:%S"),
            (normalized[:10], "%Y-%m-%d"),
        )
        for value, fmt in candidates:
            try:
                return time.mktime(time.strptime(value, fmt))
            except (TypeError, ValueError):
                continue
        return None

    def add(self, type: str, summary: str = "", detail: dict[str, Any] | None = None, **data: Any) -> None:
        item = {
            "id": uuid4().hex,
            "time": beijing_now_str(),
            "type": type,
            "summary": summary,
            "detail": detail or data,
        }
        with self._lock:
            with self.path.open("a", encoding="utf-8") as file:
                file.write(self._serialize_item(item) + "\n")
    def _cleanup_old(self, retention_days: int, *, dry_run: bool) -> dict[str, int | bool]:
        if not self.path.exists():
            return {"removed": 0, "kept": 0, "removed_size_bytes": 0, "dry_run": dry_run}
        try:
            days = max(1, int(retention_days))
        except (TypeError, ValueError):
            days = 30
        cutoff = time.time() - days * 86400
        with self._lock:
            removed = 0
            kept = 0
            removed_size_bytes = 0
            temp_path = self.path.with_name(f"{self.path.name}.cleanup-{uuid4().hex}.tmp")
            try:
                output_file = None if dry_run else temp_path.open("w", encoding="utf-8", newline="\n")
                try:
                    with self.path.open("r", encoding="utf-8", errors="ignore") as input_file:
                        for line_number, raw_line in enumerate(input_file):
                            raw_line_clean = raw_line.rstrip("\n").rstrip("\r")
                            item = self._parse_line(raw_line_clean, line_number)
                            timestamp = self._timestamp(item) if item is not None else None
                            if timestamp is not None and timestamp < cutoff:
                                removed += 1
                                removed_size_bytes += len(raw_line.encode("utf-8", errors="ignore"))
                                continue
                            kept += 1
                            if output_file is not None:
                                output_file.write((self._serialize_item(item) if item is not None else raw_line_clean) + "\n")
                finally:
                    if output_file is not None:
                        output_file.close()

                if not dry_run:
                    if removed:
                        temp_path.replace(self.path)
                    elif temp_path.exists():
                        temp_path.unlink()
            except Exception:
                if temp_path.exists():
                    try:
                        temp_path.unlink()
                    except OSError:
                        pass
                raise
        return {"removed": removed, "kept": kept, "removed_size_bytes": removed_size_bytes, "dry_run": dry_run}

    def preview_cleanup_old(self, retention_days: int) -> dict[str, int | bool]:
        return self._cleanup_old(retention_days, dry_run=True)

    def cleanup_old(self, retention_days: int) -> dict[str, int | bool]:
        return self._cleanup_old(retention_days, dry_run=False)


log_service = LogService(DATA_DIR / "logs.jsonl")


def cleanup_old_logs() -> dict[str, int]:
    from services.config import config

    return log_service.cleanup_old(config.log_retention_days)


def _auto_cleanup_worker(stop_event: threading.Event) -> None:
    while not stop_event.wait(1800):
        try:
            result = cleanup_old_logs()
            if int(result.get("removed") or 0) > 0:
                logger.info({"event": "log_auto_cleanup_done", **result})
        except Exception as exc:
            logger.error({"event": "log_auto_cleanup_failed", "error": str(exc)})


def start_log_cleanup_scheduler(stop_event: threading.Event) -> threading.Thread:
    thread = threading.Thread(target=_auto_cleanup_worker, args=(stop_event,), daemon=True, name="log-cleanup")
    thread.start()
    return thread
