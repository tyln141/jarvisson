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
