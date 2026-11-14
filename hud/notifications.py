"""Notification tray model (HUD V2.1 phase D).  Tk-free, real events only.

Sources: (1) the audit trail (approval outcomes, rejected/denied/failed tool
calls) and (2) events the HUD itself raised (emergency stop, settings errors).
Details never contain tool arguments or error text, only display-safe fields.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any

LEVELS = ("info", "ok", "warn", "error")


@dataclass(frozen=True)
class Note:
    key: str  # stable id: de-duplicates audit rows across refreshes
    ts: float
    level: str
    title: str
    detail: str = ""


def from_audit(rows: list[dict[str, Any]]) -> list[Note]:
    """Turn display-safe audit rows (newest first) into notifications."""
    notes: list[Note] = []
    for row in rows:
        event, tool = row.get("event"), str(row.get("tool", "?"))
        ts = float(row.get("ts", 0) or 0)
        key = f"{ts}:{event}:{tool}:{row.get('request_id', row.get('task_id', ''))}"
        if event == "approval":
            outcome = str(row.get("outcome") or "")
            if row.get("approved") is True:
                note = ("ok", f"Onaylandı: {tool}", "")
            elif outcome in ("timeout", "cancelled", "no_requester") or (
                outcome.startswith("requester_error")
            ):
                note = ("warn", f"Onay alınamadı: {tool}", f"sonuç: {outcome}")
            else:
                note = ("warn", f"Reddedildi: {tool}", outcome and f"sonuç: {outcome}")
        elif event == "tool_rejected":
            reason = str(row.get("reason", ""))
            note = ("warn", f"Araç çağrısı reddedildi: {tool}", reason)
        elif event == "tool_finish" and row.get("status") == "failed":
            note = ("error", f"Araç başarısız: {tool}", "")
        elif event == "policy" and row.get("action") == "deny":
            note = ("warn", f"Politika engelledi: {tool}", str(row.get("reason", "")))
        else:
            continue
        notes.append(Note(key, ts, note[0], note[1], note[2]))
    return notes


class Tray:
    """Bounded list of notifications with unread tracking."""

    def __init__(self, limit: int = 100) -> None:
        self._notes: deque[Note] = deque(maxlen=limit)
        self._keys: set[str] = set()
        self._read_upto = 0.0
        self._counter = 0

    def add(self, level: str, title: str, detail: str = "", ts: float | None = None):
        self._counter += 1
        when = time.time() if ts is None else ts
        self._push(Note(f"local:{self._counter}", when, level, title, detail))

    def absorb(self, notes: list[Note]) -> None:
        for note in notes:
            if note.key not in self._keys:
                self._push(note)

    def _push(self, note: Note) -> None:
        if len(self._notes) == self._notes.maxlen and self._notes:
            self._keys.discard(self._notes[0].key)
        self._notes.append(note)
        self._keys.add(note.key)

    def items(self) -> list[Note]:
        return sorted(self._notes, key=lambda n: n.ts, reverse=True)

    def unread(self) -> int:
        return sum(1 for n in self._notes if n.ts > self._read_upto)

    def worst_unread(self) -> str:
        levels = [n.level for n in self._notes if n.ts > self._read_upto]
        for level in ("error", "warn", "ok", "info"):
            if level in levels:
                return level
        return "info"

    def mark_read(self) -> None:
        if self._notes:
            self._read_upto = max(n.ts for n in self._notes)

    def clear(self) -> None:
        self.mark_read()
        self._notes.clear()
        self._keys.clear()
