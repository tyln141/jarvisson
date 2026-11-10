"""Ambient cancellation: tools running in worker threads poll/obey one event."""

from __future__ import annotations

import contextvars
import threading
from typing import Any, Callable

_current: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "jarvis_cancel_event", default=None
)


def current_cancel_event() -> threading.Event | None:
    return _current.get()


def is_cancelled() -> bool:
    event = _current.get()
    return bool(event and event.is_set())


def run_with_cancel(event: threading.Event | None, fn: Callable[..., Any], *args, **kwargs) -> Any:
    """Run ``fn`` with ``event`` visible to ``current_cancel_event()``."""
    token = _current.set(event)
    try:
        return fn(*args, **kwargs)
    finally:
        _current.reset(token)
