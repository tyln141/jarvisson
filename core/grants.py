"""Mission grants for autonomy level L2 (Phase 7).

A grant lets the user pre-approve ``write`` calls for one mission: which tools, which folder
roots, how many calls, for how long. It is deliberately narrow:

* only ``write`` tools - never ``high`` / ``critical`` and never externally visible or destructive
  calls (WhatsApp send, ``delete_*``)
* it is suspended while the context is tainted (untrusted screen/web content was read)
  and while the token budget is under pressure
* it expires, runs out of calls, can be revoked, and an emergency stop revokes everything
* grants live in memory only: a restart drops them
* only the user (HUD) creates grants; there is no model-facing tool that can issue one
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .policy import external_effect_reason

MAX_CALLS = 100
MAX_MINUTES = 240
MAX_TOOLS = 12
PATH_KEYS = {"path", "src", "dst", "dest", "dest_dir", "out", "output", "file", "folder", "directory",
             "background", "paths", "files"}


class GrantError(ValueError):
    pass


@dataclass
class Grant:
    id: str
    mission_id: str
    tools: frozenset[str]
    roots: tuple[str, ...]
    max_calls: int
    expires_at: float
    created: float = 0.0
    used: int = 0
    state: str = "active"  # active | revoked
    reason: str = ""

    def is_active(self, now: float) -> bool:
        return self.state == "active" and now < self.expires_at and self.used < self.max_calls


@dataclass
class _Shared:
    book: Any = None
    lock: threading.Lock = field(default_factory=threading.Lock)


_SHARED = _Shared()


def shared() -> GrantBook:
    """Process-wide book used by the production policy, the gateway and the HUD."""
    with _SHARED.lock:
        if _SHARED.book is None:
            _SHARED.book = GrantBook()
        return _SHARED.book


def _inside(path: str, roots: Iterable[str]) -> bool:
    roots = list(roots)
    base = roots[0]
    candidate = path if os.path.isabs(path) else os.path.join(base, path)
    real = os.path.normcase(os.path.realpath(candidate))
    for root in roots:
        real_root = os.path.normcase(os.path.realpath(root))
        try:
            if os.path.commonpath([real, real_root]) == real_root:
                return True
        except ValueError:  # different drives
            continue
    return False


def _path_values(args: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key, value in args.items():
        lowered = str(key).lower()
        if lowered in PATH_KEYS or lowered.endswith(("_path", "_dir", "_file")):
            items = value if isinstance(value, (list, tuple)) else [value]
            values += [str(v) for v in items if isinstance(v, (str, Path)) and str(v).strip()]
    return values


class GrantBook:
    def __init__(self, *, clock: Callable[[], float] = time.time,
                 budget_ok: Callable[[], bool] = lambda: True) -> None:
        self.clock = clock
        self.budget_ok = budget_ok
        self._grants: dict[str, Grant] = {}
        self._lock = threading.RLock()

    # ── issuing (HUD only) ──────────────────────────────────────────────────
    def issue(self, mission_id: str, tools: list[str], spec_of: Callable[[str], Any], *, minutes: int = 30,
              max_calls: int = 20, roots: Iterable[str] = ()) -> Grant:
        names = list(dict.fromkeys(str(t) for t in tools))
        if not names or len(names) > MAX_TOOLS:
            raise GrantError(f"1-{MAX_TOOLS} araç seçilmeli.")
        if not 1 <= int(max_calls) <= MAX_CALLS:
            raise GrantError(f"Çağrı sınırı 1-{MAX_CALLS} olmalı.")
        if not 1 <= int(minutes) <= MAX_MINUTES:
            raise GrantError(f"Süre 1-{MAX_MINUTES} dakika olmalı.")
        for name in names:
            spec = spec_of(name)
            if spec is None:
                raise GrantError(f"Bilinmeyen araç: {name}")
            if spec.risk_level != "write":
                raise GrantError(f"'{name}' ({spec.risk_level}) izin paketine alınamaz; yalnızca 'write' araçlar.")
            if external_effect_reason(name, {"send_now": True}):
                raise GrantError(f"'{name}' dış etkili/yıkıcı; her seferinde onay ister.")
        now = self.clock()
        grant = Grant(uuid.uuid4().hex[:8], str(mission_id), frozenset(names),
                      tuple(str(r) for r in roots if str(r).strip()), int(max_calls), now + int(minutes) * 60,
                      created=now)
        with self._lock:
            self._grants[grant.id] = grant
        return grant

    # ── use ─────────────────────────────────────────────────────────────────
    def authorize(self, spec: Any, args: dict[str, Any], *, tainted: bool = False,
                  consume: bool = True) -> Grant | None:
        if tainted or spec.risk_level != "write" or not self.budget_ok():
            return None
        now = self.clock()
        with self._lock:
            for grant in self._grants.values():
                if not grant.is_active(now) or spec.name not in grant.tools:
                    continue
                if grant.roots and any(not _inside(p, grant.roots) for p in _path_values(args)):
                    continue
                if consume:
                    grant.used += 1
                return grant
        return None

    # ── ending ──────────────────────────────────────────────────────────────
    def revoke(self, grant_id: str, reason: str = "") -> bool:
        with self._lock:
            grant = self._grants.get(grant_id)
            if grant is None or grant.state != "active":
                return False
            grant.state, grant.reason = "revoked", reason
            return True

    def revoke_mission(self, mission_id: str, reason: str = "görev bitti") -> int:
        with self._lock:
            ids = [g.id for g in self._grants.values() if g.mission_id == mission_id and g.state == "active"]
        return sum(self.revoke(i, reason) for i in ids)

    def revoke_all(self, reason: str = "acil durdurma") -> int:
        with self._lock:
            ids = [g.id for g in self._grants.values() if g.state == "active"]
        return sum(self.revoke(i, reason) for i in ids)

    def active(self) -> list[Grant]:
        now = self.clock()
        with self._lock:
            return [g for g in self._grants.values() if g.is_active(now)]

    def describe(self, grant: Grant) -> str:
        left = max(0, int(grant.expires_at - self.clock()))
        roots = ", ".join(Path(r).name or r for r in grant.roots) or "kısıtsız"
        return (f"Görev {grant.mission_id}: araçlar {', '.join(sorted(grant.tools))}; klasör: {roots}; "
                f"{grant.used}/{grant.max_calls} çağrı; {left // 60} dk kaldı")


def revoke_on_finish(bus: Any, book: GrantBook) -> Callable[[], None]:
    """A grant dies with its mission (completed, failed or cancelled)."""
    def handler(_topic: str, payload: dict) -> None:
        job_id = str(payload.get("job_id") or "")
        if job_id:
            book.revoke_mission(job_id, "görev bitti")

    return bus.subscribe("job.finished", handler)
