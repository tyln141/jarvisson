"""Thread-safe publish/subscribe bus (Agent Core -> HUD, Live, logs)."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

Handler = Callable[[str, dict], None]


class EventBus:
    def __init__(self, history: int = 200) -> None:
        self._subs: list[tuple[str, Handler]] = []
        self._lock = threading.Lock()
        self._history: deque[dict] = deque(maxlen=history)

    def subscribe(self, prefix: str, handler: Handler) -> Callable[[], None]:
        entry = (prefix, handler)
        with self._lock:
            self._subs.append(entry)

        def unsubscribe() -> None:
            with self._lock:
                if entry in self._subs:
                    self._subs.remove(entry)

        return unsubscribe

    def publish(self, topic: str, **data: Any) -> None:
        payload = dict(data, topic=topic, ts=time.time())
        with self._lock:
            self._history.append(payload)
            targets = [h for p, h in self._subs if topic.startswith(p)]
        for handler in targets:
            try:
                handler(topic, payload)
            except Exception as exc:  # a broken subscriber must not break the publisher
                print(f"[EventBus] {topic}: {type(exc).__name__}: {exc}")

    def recent(self, prefix: str = "", limit: int = 50) -> list[dict]:
        with self._lock:
            items = [e for e in self._history if e["topic"].startswith(prefix)]
        return items[-limit:]
