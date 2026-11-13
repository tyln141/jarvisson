"""L3 routines (Phase 8): user-approved, bounded, reversible scheduled jobs.

* a routine is a short fixed list of tool steps; the model may only PROPOSE one (state `pending`)
* approval is a HUD-only action and is bound to the exact definition (digest); any later edit of
  the file drops the routine back to `pending`
* only `read` tools (that do not read untrusted content) and a small allow-list of reversible
  `write` tools may be used; high/critical, externally visible and destructive tools never
* limits: interval >= 15 min, <= 24 runs/day, <= 5 steps; three failures in a row disable it
* the scheduler stops on the kill switch and under budget pressure; steps run through the normal
  tool gateway (policy, audit); reports never contain step arguments or tool output
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from .policy import external_effect_reason
from .results import DENIED_MARKERS, is_failure

REVERSIBLE_WRITE_TOOLS = frozenset({"file_mkdir", "kb_index", "project_memory_save", "draft_create"})
MIN_INTERVAL, MAX_INTERVAL = 15, 1440
MAX_RUNS_PER_DAY = 24
MAX_STEPS = 5
MAX_ARGS_CHARS = 2000
FAILURES_TO_DISABLE = 3


class RoutineError(ValueError):
    pass


@dataclass
class Step:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class Routine:
    id: str
    name: str
    steps: list[Step]
    every_minutes: int
    max_runs_per_day: int
    state: str = "pending"  # pending | approved | disabled
    approved_digest: str = ""
    last_run: float = 0.0
    runs_today: int = 0
    day: str = ""
    failures: int = 0
    last_status: str = ""

    @property
    def digest(self) -> str:
        body = json.dumps({"name": self.name, "steps": [[s.tool, s.args] for s in self.steps],
                           "every": self.every_minutes, "max": self.max_runs_per_day}, sort_keys=True)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()


def validate_step(tool: str, spec: Any) -> None:
    if spec is None:
        raise RoutineError(f"Bilinmeyen araç: {tool}")
    if external_effect_reason(tool, {"send_now": True}):
        raise RoutineError(f"'{tool}' dış etkili/yıkıcı; rutinde kullanılamaz.")
    if getattr(spec, "taints_context", False):
        raise RoutineError(f"'{tool}' güvenilmeyen içerik okur; gözetimsiz rutinde kullanılamaz.")
    risk = getattr(spec, "risk_level", "write")
    if risk == "read":
        return
    if risk == "write" and tool in REVERSIBLE_WRITE_TOOLS:
        return
    raise RoutineError(f"'{tool}' ({risk}) rutinde kullanılamaz; yalnızca okuma ve geri alınabilir yazma araçları.")


class RoutineStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._routines: dict[str, Routine] = {}
        self._load()

    # ── persistence ─────────────────────────────────────────────────────────
    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("routines", []) if isinstance(raw, dict) else []
        except (OSError, ValueError):
            items = []
        for item in items if isinstance(items, list) else []:
            try:
                steps = [Step(str(s["tool"]), dict(s.get("args") or {})) for s in item["steps"]]
                fields = {k: item[k] for k in ("id", "name", "every_minutes", "max_runs_per_day", "state",
                                               "approved_digest", "last_run", "runs_today", "day", "failures",
                                               "last_status") if k in item}
                routine = Routine(steps=steps, **fields)
                self._routines[routine.id] = routine
            except (KeyError, TypeError, ValueError):
                continue

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"routines": [asdict(r) for r in self._routines.values()]}
        text = json.dumps(payload, ensure_ascii=False, indent=1)
        tmp = self.path.with_suffix(".tmp")
        for attempt in range(6):
            try:
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(self.path)  # atomic; indexers/antivirus can briefly lock the target on Windows
                return
            except PermissionError:
                time.sleep(0.05 * (attempt + 1))
        self.path.write_text(text, encoding="utf-8")
        tmp.unlink(missing_ok=True)

    # ── queries ─────────────────────────────────────────────────────────────
    def list(self) -> list[Routine]:
        with self._lock:
            return list(self._routines.values())

    def get(self, routine_id: str) -> Routine | None:
        with self._lock:
            return self._routines.get(routine_id)

    def state_of(self, routine_id: str) -> str:
        routine = self.get(routine_id)
        if routine is None:
            return "missing"
        if routine.state == "disabled":
            return "disabled"
        return "approved" if routine.state == "approved" and routine.approved_digest == routine.digest else "pending"

    # ── changes ─────────────────────────────────────────────────────────────
    def propose(self, name: str, steps: list[Step], spec_of: Callable[[str], Any], *, every_minutes: int = 60,
                max_runs_per_day: int = 4) -> Routine:
        name = " ".join(str(name or "").split())[:60]
        if not name:
            raise RoutineError("Rutin adı boş.")
        if not 1 <= len(steps) <= MAX_STEPS:
            raise RoutineError(f"Adım sayısı 1-{MAX_STEPS} olmalı.")
        if not MIN_INTERVAL <= int(every_minutes) <= MAX_INTERVAL:
            raise RoutineError(f"Aralık {MIN_INTERVAL}-{MAX_INTERVAL} dakika olmalı.")
        if not 1 <= int(max_runs_per_day) <= MAX_RUNS_PER_DAY:
            raise RoutineError(f"Günlük çalışma sınırı 1-{MAX_RUNS_PER_DAY} olmalı.")
        for step in steps:
            validate_step(step.tool, spec_of(step.tool))
            if len(json.dumps(step.args, default=str)) > MAX_ARGS_CHARS:
                raise RoutineError("Adım argümanları çok büyük.")
        routine = Routine(uuid.uuid4().hex[:8], name, steps, int(every_minutes), int(max_runs_per_day))
        with self._lock:
            self._routines[routine.id] = routine
            self._save()
        return routine

    def approve(self, routine_id: str) -> bool:
        """HUD only. Pins the current definition."""
        with self._lock:
            routine = self._routines.get(routine_id)
            if routine is None:
                return False
            routine.state, routine.approved_digest, routine.failures = "approved", routine.digest, 0
            self._save()
            return True

    def disable(self, routine_id: str) -> bool:
        with self._lock:
            routine = self._routines.get(routine_id)
            if routine is None:
                return False
            routine.state = "disabled"
            self._save()
            return True

    def delete(self, routine_id: str) -> bool:
        with self._lock:
            if self._routines.pop(routine_id, None) is None:
                return False
            self._save()
            return True

    def record(self, routine: Routine, status: str, now: float, day: str) -> None:
        with self._lock:
            if routine.day != day:
                routine.day, routine.runs_today = day, 0
            routine.last_run, routine.last_status = now, status
            routine.runs_today += 1
            routine.failures = 0 if status == "ok" else routine.failures + 1
            if routine.failures >= FAILURES_TO_DISABLE:
                routine.state = "disabled"
            self._save()


@dataclass
class RunReport:
    routine_id: str
    name: str
    status: str  # ok | failed
    steps_run: int
    total: int
    reason: str = ""

    def text(self) -> str:
        suffix = f" — {self.reason}" if self.reason else ""
        return f"Rutin '{self.name}': {self.status} ({self.steps_run}/{self.total} adım){suffix}"


class RoutineScheduler:
    def __init__(self, store: RoutineStore, run_step: Callable[[str, dict], str], *,
                 clock: Callable[[], float] = time.time, kill_switch: Callable[[], bool] = lambda: False,
                 budget_ok: Callable[[], bool] = lambda: True, spec_of: Callable[[str], Any] | None = None,
                 on_report: Callable[[RunReport], None] | None = None) -> None:
        self.store = store
        self.run_step = run_step
        self.clock = clock
        self.kill_switch = kill_switch
        self.budget_ok = budget_ok
        self.spec_of = spec_of
        self.on_report = on_report

    def _day(self, now: float) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(now))

    def _due(self, routine: Routine, now: float) -> bool:
        if self.store.state_of(routine.id) != "approved":
            return False
        runs = routine.runs_today if routine.day == self._day(now) else 0
        return runs < routine.max_runs_per_day and now - routine.last_run >= routine.every_minutes * 60

    def tick(self) -> list[RunReport]:
        if self.kill_switch() or not self.budget_ok():
            return []
        now = self.clock()
        reports = [self._run(r, now) for r in self.store.list() if self._due(r, now)]
        return reports

    def _run(self, routine: Routine, now: float) -> RunReport:
        report = RunReport(routine.id, routine.name, "ok", 0, len(routine.steps))
        for step in routine.steps:
            try:
                if self.spec_of is not None:
                    validate_step(step.tool, self.spec_of(step.tool))
                result = self.run_step(step.tool, dict(step.args))
            except RoutineError as exc:
                report.status, report.reason = "failed", str(exc)
                break
            except Exception as exc:  # contained: a routine never takes the app down
                report.status, report.reason = "failed", f"{type(exc).__name__}"
                break
            lowered = str(result).lower()
            if is_failure(result) or any(m in lowered[:300] for m in DENIED_MARKERS):
                report.status, report.reason = "failed", f"'{step.tool}' adımı başarısız veya reddedildi"
                break
            report.steps_run += 1
        self.store.record(routine, report.status, now, self._day(now))
        if self.on_report is not None:
            try:
                self.on_report(report)
            except Exception:
                pass
        return report


@lru_cache(maxsize=1)
def shared_store() -> RoutineStore:
    from .jobs import default_data_dir
    return RoutineStore(default_data_dir() / "routines.json")


def start_background(scheduler: RoutineScheduler, stop: threading.Event, interval_s: float = 30.0) -> threading.Thread:
    def loop() -> None:
        while not stop.wait(interval_s):
            try:
                scheduler.tick()
            except Exception as exc:
                print(f"[Routines] {type(exc).__name__}")

    thread = threading.Thread(target=loop, name="routines", daemon=True)
    thread.start()
    return thread
