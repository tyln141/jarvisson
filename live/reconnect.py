"""Reconnect policy for the Live session: error classification + backoff."""

from __future__ import annotations

import random
import re
from typing import Callable

AUTH_MARKERS = ("401", "403", "unauthenticated", "permission_denied", "api key not valid",
                "api_key_invalid", "invalid api key", "api key expired")
QUOTA_MARKERS = ("429", "quota", "resource_exhausted", "rate limit", "too many requests")
UNSUPPORTED_MARKERS = ("1007", "invalid_argument", "unsupported", "not supported", "unknown field",
                       "invalid json payload", "cannot find field")
NETWORK_MARKERS = ("1006", "1011", "1001", "1012", "websocket", "getaddrinfo", "timed out", "timeout",
                   "connection", "unavailable", "503", "reset by peer", "ssl", "eof")


BILLING_MARKERS = ("billing", "free tier", "free-tier", "not eligible", "eligibility")
# Retrying cannot fix these; stop reconnecting.
TERMINAL_KINDS = frozenset({"billing", "policy"})
_POLICY_CODE = re.compile(r"(?<!\d)1008(?!\d)")


def _close_code(exc: BaseException) -> int | None:
    """WebSocket close code of the exception (websockets: ``rcvd.code``), if any."""
    for holder in (exc, getattr(exc, "rcvd", None)):
        code = getattr(holder, "code", None)
        if isinstance(code, int) and not isinstance(code, bool):
            return code
    return None


def classify_error(exc: BaseException) -> str:
    """-> 'billing' | 'policy' | 'auth' | 'quota' | 'unsupported' | 'network'
    | 'unknown'

    'billing' (1008/eligibility text) and 'policy' (other 1008) are terminal:
    see TERMINAL_KINDS. They are checked first because ``ConnectionClosedError``
    would otherwise look like 'network'.
    """
    text = f"{type(exc).__name__} {exc}".lower()
    is_1008 = _close_code(exc) == 1008 or bool(_POLICY_CODE.search(text))
    billing_text = any(m in text for m in BILLING_MARKERS)
    if billing_text and (is_1008 or "set up billing" in text):
        return "billing"
    if is_1008:
        return "policy"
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
