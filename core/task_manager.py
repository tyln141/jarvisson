"""In-memory task ledger with a real cancellation contract.

Cancellation is cooperative: each task owns a ``threading.Event`` that tools
may poll, and cancel hooks (e.g. "kill this subprocess") run immediately.  A
task that reached a terminal state can never change state again, so a tool
that finishes after Emergency Stop cannot flip ``cancelled`` to ``completed``.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, asdict
from typing import Any, Callable

from .redaction import redact

TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})


def _safe_args(args: dict[str, Any] | None) -> dict[str, Any]:
    cleaned = redact(dict(args or {}), max_str=500)
    return cleaned if isinstance(cleaned, dict) else {}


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
    def __init__(self, max_records: int = 200, history: Any = None) -> None:
        self.history = history  # optional TaskHistory; failures never reach the caller
        self._max_records = max(20, int(max_records))
        self._records: dict[str, TaskRecord] = {}
        self._order: list[str] = []
        self._cancel_events: dict[str, threading.Event] = {}
        self._cancel_hooks: dict[str, list[Callable[[], None]]] = {}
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
            self._cancel_events[task_id] = threading.Event()
            self._prune()
        return task_id

    def _prune(self) -> None:
        """Drop the oldest *finished* records; never drop a running task."""
        index = 0
        while len(self._order) > self._max_records and index < len(self._order):
            old_id = self._order[index]
            record = self._records.get(old_id)
            if record is not None and record.status not in TERMINAL_STATES:
                index += 1
                continue
            self._order.pop(index)
            self._records.pop(old_id, None)
            self._cancel_events.pop(old_id, None)
            self._cancel_hooks.pop(old_id, None)

    def get(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            return self._records.get(task_id)

    def _persist(self, snapshot: dict[str, Any]) -> None:
        history = self.history
        if history is None:
            return
        try:
            history.record(snapshot)
        except Exception:  # history is best-effort; the ledger stays authoritative
            pass

    def cancel_event(self, task_id: str) -> threading.Event:
        """Event a running tool can poll; set when the task is cancelled."""
        with self._lock:
            return self._cancel_events.setdefault(task_id, threading.Event())

    def add_cancel_hook(self, task_id: str, hook: Callable[[], None]) -> None:
        with self._lock:
            record = self._records.get(task_id)
            already_cancelled = record is not None and record.status == "cancelled"
            if not already_cancelled:
                self._cancel_hooks.setdefault(task_id, []).append(hook)
        if already_cancelled:
            self._run_hook(hook)

    @staticmethod
    def _run_hook(hook: Callable[[], None]) -> None:
        try:
            hook()
        except Exception as exc:  # a failing hook must not block other cancels
            print(f"[TaskManager] iptal kancası başarısız: {type(exc).__name__}: {exc}")

    def finish(self, task_id: str, *, status: str = "completed", error: str = "") -> bool:
        """Finish a running task. Returns False if it was already terminal."""
        with self._lock:
            record = self._records.get(task_id)
            if not record or record.status in TERMINAL_STATES:
                return False
            record.status = status
            record.error = str(error or "")[:240]
            record.finished_at = time.time()
            self._cancel_hooks.pop(task_id, None)
            snapshot = asdict(record)
        self._persist(snapshot)
        return True

    def cancel(self, task_id: str, reason: str = "İptal edildi") -> bool:
        with self._lock:
            record = self._records.get(task_id)
            if not record or record.status != "running":
                return False
            record.status = "cancelled"
            record.error = reason[:240]
            record.finished_at = time.time()
            self._cancel_events.setdefault(task_id, threading.Event()).set()
            hooks = self._cancel_hooks.pop(task_id, [])
            snapshot = asdict(record)
        self._persist(snapshot)
        for hook in hooks:
            self._run_hook(hook)
        return True

    def cancel_running(self, reason: str = "Acil durdurma") -> int:
        with self._lock:
            running = [tid for tid, rec in self._records.items() if rec.status == "running"]
        return sum(1 for task_id in running if self.cancel(task_id, reason))

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [asdict(self._records[task_id]) for task_id in self._order if task_id in self._records]
