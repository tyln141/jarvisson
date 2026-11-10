"""Small in-memory task ledger used by the first Agent Core integration."""

from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import dataclass, asdict
from typing import Any


_SECRET_KEY_RE = re.compile(r"(?i)(api[_-]?key|token|secret|password|credential)")


def _safe_args(args: dict[str, Any] | None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in (args or {}).items():
        result[key] = "[REDACTED]" if _SECRET_KEY_RE.search(str(key)) else value
    return result


@dataclass
class TaskRecord:
    task_id: str
    tool_name: str
    args: dict[str, Any]
    status: str
    created_at: float
    finished_at: float | None = None
    error: str = ""


class TaskManager:
    def __init__(self, max_records: int = 200) -> None:
        self._max_records = max(20, int(max_records))
        self._records: dict[str, TaskRecord] = {}
        self._order: list[str] = []
        self._lock = threading.RLock()

    def start(self, tool_name: str, args: dict[str, Any] | None = None) -> str:
        task_id = uuid.uuid4().hex[:12]
        record = TaskRecord(
            task_id=task_id,
            tool_name=tool_name,
            args=_safe_args(args),
            status="running",
            created_at=time.time(),
        )
        with self._lock:
            self._records[task_id] = record
            self._order.append(task_id)
            while len(self._order) > self._max_records:
                old_id = self._order.pop(0)
                self._records.pop(old_id, None)
        return task_id

    def finish(self, task_id: str, *, status: str = "completed", error: str = "") -> None:
        with self._lock:
            record = self._records.get(task_id)
            if not record:
                return
            record.status = status
            record.error = str(error or "")[:240]
            record.finished_at = time.time()

    def cancel_running(self, reason: str = "Acil durdurma") -> int:
        changed = 0
        with self._lock:
            for record in self._records.values():
                if record.status == "running":
                    record.status = "cancelled"
                    record.error = reason[:240]
                    record.finished_at = time.time()
                    changed += 1
        return changed

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [asdict(self._records[task_id]) for task_id in self._order if task_id in self._records]
