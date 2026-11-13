"""Explicit task lifecycle with validated transitions.

PENDING -> PLANNING -> RUNNING <-> WAITING_APPROVAL -> COMPLETED | FAILED | CANCELLED

A terminal state never changes, so a late worker result cannot turn CANCELLED into
COMPLETED. ``state_of_job`` maps the persistent job row (status + checkpoint phase)
onto these states; ``interrupted`` is FAILED-but-recoverable.
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Callable
from enum import Enum
from typing import Any


class TaskState(str, Enum):  # noqa: UP042 - str mixin keeps json/db values plain
    PENDING = "PENDING"
    PLANNING = "PLANNING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


S = TaskState
TERMINAL = frozenset({S.COMPLETED, S.FAILED, S.CANCELLED})
_ABORT = {S.FAILED, S.CANCELLED}
TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    S.PENDING: frozenset({S.PLANNING, S.RUNNING} | _ABORT),
    S.PLANNING: frozenset({S.RUNNING} | _ABORT),
    S.RUNNING: frozenset({S.PLANNING, S.WAITING_APPROVAL, S.COMPLETED} | _ABORT),
    S.WAITING_APPROVAL: frozenset({S.RUNNING} | _ABORT),
    S.COMPLETED: frozenset(),
    S.FAILED: frozenset(),
    S.CANCELLED: frozenset(),
}


class InvalidTransition(ValueError):
    pass


class TaskLifecycle:
    def __init__(self, state: TaskState = S.PENDING,
                 on_change: Callable[[TaskState, TaskState], Any] | None = None) -> None:
        self._state = state
        self._lock = threading.Lock()
        self.on_change = on_change

    @property
    def state(self) -> TaskState:
        with self._lock:
            return self._state

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    def try_transition(self, new: TaskState) -> bool:
        """Atomic. False (state unchanged) when the move is not allowed."""
        with self._lock:
            old = self._state
            if new == old and old not in TERMINAL:
                return True
            if new not in TRANSITIONS[old]:
                return False
            self._state = new
        listener = self.on_change
        if listener is not None:
            with contextlib.suppress(Exception):  # a broken observer must not corrupt it
                listener(old, new)
        return True

    def transition(self, new: TaskState) -> None:
        old = self.state
        if not self.try_transition(new):
            raise InvalidTransition(f"{old.value} -> {new.value} geçersiz geçiş")


_STATUS_MAP = {
    "queued": S.PENDING, "running": S.RUNNING, "completed": S.COMPLETED,
    "failed": S.FAILED, "cancelled": S.CANCELLED, "interrupted": S.FAILED,
}
_RUNNING_PHASES = {S.PLANNING, S.RUNNING, S.WAITING_APPROVAL}


def state_of_job(job: dict) -> TaskState:
    state = _STATUS_MAP.get(str(job.get("status")), S.FAILED)
    if state is not S.RUNNING:
        return state
    try:
        phase = json.loads(job.get("checkpoint") or "{}").get("phase")
        candidate = TaskState(phase)
    except (ValueError, TypeError, AttributeError):
        return state
    return candidate if candidate in _RUNNING_PHASES else state


def is_recoverable(job: dict) -> bool:
    return job.get("status") == "interrupted"
