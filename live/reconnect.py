"""Reconnect policy for the Live session: error classification + backoff."""

from __future__ import annotations

import random
from typing import Callable

AUTH_MARKERS = ("401", "403", "unauthenticated", "permission_denied", "api key not valid",
                "api_key_invalid", "invalid api key", "api key expired")
QUOTA_MARKERS = ("429", "quota", "resource_exhausted", "rate limit", "too many requests")
UNSUPPORTED_MARKERS = ("1007", "invalid_argument", "unsupported", "not supported", "unknown field",
                       "invalid json payload", "cannot find field")
NETWORK_MARKERS = ("1006", "1011", "1001", "1012", "websocket", "getaddrinfo", "timed out", "timeout",
                   "connection", "unavailable", "503", "reset by peer", "ssl", "eof")


def classify_error(exc: BaseException) -> str:
    """-> 'auth' | 'quota' | 'unsupported' | 'network' | 'unknown'"""
    text = f"{type(exc).__name__} {exc}".lower()
    if any(m in text for m in AUTH_MARKERS):
        return "auth"
    if any(m in text for m in QUOTA_MARKERS):
        return "quota"
    if any(m in text for m in UNSUPPORTED_MARKERS):
        return "unsupported"
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)) or any(m in text for m in NETWORK_MARKERS):
        return "network"
    return "unknown"


class Backoff:
    """Exponential backoff with jitter; ``reset`` after a healthy session."""

    def __init__(self, base: float = 1.0, cap: float = 60.0, jitter: float = 0.25,
                 rng: Callable[[], float] = random.random) -> None:
        self.base, self.cap, self.jitter, self.rng = base, cap, jitter, rng
        self.attempt = 0

    def next(self) -> float:
        delay = min(self.cap, self.base * (2 ** self.attempt))
        self.attempt += 1
        return delay * (1 - self.jitter + 2 * self.jitter * self.rng())

    def reset(self) -> None:
        self.attempt = 0


def delay_for(kind: str, backoff: Backoff) -> float:
    delay = backoff.next()
    return max(delay, 30.0) if kind == "quota" else delay
