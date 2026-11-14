"""Append-only JSONL audit log. Writing never raises into the caller."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .redaction import redact


def default_audit_dir() -> Path:
    override = os.environ.get("JARVIS_DATA_DIR")
    if override:
        return Path(override) / "audit"
    base = Path(os.environ.get("APPDATA") or (Path.home() / ".jarvis"))
    return base / "JARVIS" / "audit"


class AuditLog:
    def __init__(self, directory: Path | None = None, *, enabled: bool = True) -> None:
        self.directory = Path(directory) if directory else default_audit_dir()
        self.enabled = enabled
        self._lock = threading.Lock()
        self._warned = False

    def _path_for_today(self) -> Path:
        return self.directory / f"audit-{datetime.now().strftime('%Y-%m-%d')}.jsonl"

    def record(self, event: str, **fields: Any) -> None:
        if not self.enabled:
            return
        entry = {"ts": round(time.time(), 3), "event": event}
        entry.update(redact(fields))
        try:
            line = json.dumps(entry, ensure_ascii=False)
            with self._lock:
                self.directory.mkdir(parents=True, exist_ok=True)
                with open(self._path_for_today(), "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
        except Exception as exc:  # audit must never break a tool call
            if not self._warned:
                self._warned = True
                print(f"[Audit] Yazılamadı: {type(exc).__name__}: {exc}")


# Fields the HUD may show.  ``args`` is deliberately excluded: it can hold paths
# and private content even after redaction.
SAFE_FIELDS = (
    "ts", "event", "tool", "risk", "action", "approved", "outcome", "status",
    "request_id", "task_id",
)  # fmt: skip
_REASON_EVENTS = {"policy", "approval", "tool_rejected", "grant_used", "grants_revoked"}


def read_events(
    directory: Path | None = None,
    *,
    limit: int = 200,
    days: int = 2,
    event: str | None = None,
    tool: str | None = None,
    risk: str | None = None,
) -> list[dict[str, Any]]:
    """Newest-first, display-safe audit entries from the last ``days`` log files.

    Unreadable or malformed lines are skipped; a missing directory gives ``[]``.
    """
    root = Path(directory) if directory else default_audit_dir()
    try:
        files = sorted(root.glob("audit-*.jsonl"), reverse=True)[: max(1, days)]
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            if not isinstance(raw, dict):
                continue
            if event and raw.get("event") != event:
                continue
            if tool and tool.lower() not in str(raw.get("tool", "")).lower():
                continue
            if risk and raw.get("risk") != risk:
                continue
            row = {k: raw[k] for k in SAFE_FIELDS if k in raw}
            if raw.get("event") in _REASON_EVENTS and raw.get("reason"):
                row["reason"] = redact(str(raw["reason"]), max_str=160)
            rows.append(row)
            if len(rows) >= limit:
                return rows
    return rows
