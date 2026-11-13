"""Deep, shared secret/PII redaction used by the audit log and task ledger."""

from __future__ import annotations

import re
from typing import Any

SECRET_KEY_RE = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|passwd|credential|authorization|private[_-]?key)"
)
SECRET_VALUE_RE = re.compile(
    r"(?i)(?:AIza[0-9a-z_-]{20,}|sk-[0-9a-z_-]{16,}|gh[pousr]_[0-9a-z_-]{20,}|"
    r"xox[baprs]-[0-9a-z-]{10,}|ya29\.[0-9a-z_-]{20,}|Bearer\s+[0-9a-z._-]{16,})"
)
REDACTED = "[REDACTED]"
MAX_DEPTH = 6


def redact(value: Any, *, max_str: int = 200, _depth: int = 0) -> Any:
    """Return a JSON-safe copy with secrets masked and long strings truncated."""
    if _depth > MAX_DEPTH:
        return "[...]"
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if SECRET_KEY_RE.search(str(key)):
                result[str(key)] = REDACTED
            else:
                result[str(key)] = redact(item, max_str=max_str, _depth=_depth + 1)
        return result
    if isinstance(value, (list, tuple, set)):
        return [redact(item, max_str=max_str, _depth=_depth + 1) for item in list(value)[:50]]
    if isinstance(value, str):
        text = SECRET_VALUE_RE.sub(REDACTED, value)
        if len(text) > max_str:
            text = text[:max_str] + f"…(+{len(text) - max_str})"
        return text
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact(str(value), max_str=max_str, _depth=_depth + 1)


_SECRET_LINE = re.compile(
    r"(?im)^(?P<head>[^\n]*?(?:api[_-]?key|token|secret|password|passwd|credential|private[_-]?key)"
    r"[^=:\n]*[=:]\s*)(?P<value>\S[^\n]*)$")


def mask_secrets(text: str) -> str:
    """Mask secret-looking values inside free text (token shapes and ``KEY=value`` lines)."""
    text = SECRET_VALUE_RE.sub(REDACTED, str(text))
    return _SECRET_LINE.sub(lambda m: m.group("head") + REDACTED, text)
