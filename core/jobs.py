"""Persistent background jobs: SQLite store + prioritized, resource-limited runner.

* States: queued -> running -> completed | failed | cancelled | interrupted
* A terminal state never changes (a cancelled job cannot become completed).
* Cancellation is real: each job owns a ``threading.Event`` that is ambient
  (``core.cancel``) for everything the job runs, so ``run_cancellable`` kills
  child processes.
* ``interrupted`` = app closed while queued/running; ``resume`` re-queues it
  with its last checkpoint.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .cancel import run_with_cancel
from .events import EventBus
from .redaction import redact

TERMINAL = frozenset({"completed", "failed", "cancelled", "interrupted"})
# Legal moves for set_status. "completed" needs a real run; a queued job can only start,
# be cancelled, fail or be interrupted.
ALLOWED_NEXT = {
    "queued": frozenset({"running", "cancelled", "failed", "interrupted"}),
    "running": frozenset({"completed", "failed", "cancelled", "interrupted"}),
}
DEFAULT_LIMITS = {"default": 4, "adobe": 1, "gpu": 1, "net": 4, "dev": 2}


def default_data_dir() -> Path:
    override = os.environ.get("JARVIS_DATA_DIR")
    if override:
        return Path(override)
    base = Path(os.environ.get("APPDATA") or (Path.home() / ".jarvis"))
    return base / "JARVIS"


class JobStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else default_data_dir() / "jarvis.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, kind TEXT, goal TEXT, status TEXT, priority INTEGER,
                resource TEXT, created REAL, updated REAL, started REAL, finished REAL,
                progress REAL DEFAULT 0, message TEXT DEFAULT '', result TEXT DEFAULT '',
                error TEXT DEFAULT '', payload TEXT DEFAULT '{}', checkpoint TEXT DEFAULT '{}')"""
        )
        self._db.commit()

    def create(self, kind, goal, payload, priority, resource) -> str:
        job_id = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock:
            self._db.execute(
                "INSERT INTO jobs(id,kind,goal,status,priority,resource,created,updated,payload)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (job_id, kind, goal[:500], "queued", priority, resource, now, now,
                 json.dumps(redact(payload, max_str=2000), ensure_ascii=False)),
            )
            self._db.commit()
        return job_id

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def list(self, status: str | None = None, limit: int = 50) -> list[dict]:
        query, args = "SELECT * FROM jobs", []
        if status:
            query += " WHERE status=?"
            args.append(status)
        query += " ORDER BY created DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            return [dict(r) for r in self._db.execute(query, args).fetchall()]

    def set_status(self, job_id: str, status: str, **fields: Any) -> bool:
        """Transition unless already terminal. ``interrupted`` may be re-queued."""
        with self._lock:
            row = self._db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["status"] in TERMINAL:
                return False
            if status not in ALLOWED_NEXT.get(row["status"], frozenset()):
                return False
            return self._write(job_id, status, fields)

    def _write(self, job_id, status, fields) -> bool:
        now = time.time()
        cols = {"status": status, "updated": now}
        if status == "running":
            cols["started"] = now
        if status in TERMINAL:
            cols["finished"] = now
        cols.update({k: v for k, v in fields.items() if k in ("progress", "message", "result", "error", "checkpoint")})
        names = ",".join(f"{k}=?" for k in cols)
        self._db.execute(f"UPDATE jobs SET {names} WHERE id=?", [*cols.values(), job_id])
        self._db.commit()
        return True

    def requeue(self, job_id: str) -> bool:
        with self._lock:
            row = self._db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["status"] != "interrupted":
                return False
            self._db.execute("UPDATE jobs SET status='queued', finished=NULL, error='', updated=? WHERE id=?",
                             (time.time(), job_id))
            self._db.commit()
            return True

    def update_progress(self, job_id, progress=None, message=None, checkpoint=None) -> None:
        with self._lock:
            row = self._db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["status"] in TERMINAL:
                return
            fields = {}
            if progress is not None:
                fields["progress"] = float(max(0.0, min(1.0, progress)))
            if message is not None:
                fields["message"] = str(message)[:300]
            if checkpoint is not None:
                fields["checkpoint"] = json.dumps(redact(checkpoint, max_str=2000), ensure_ascii=False)
            if fields:
                names = ",".join(f"{k}=?" for k in fields)
                self._db.execute(f"UPDATE jobs SET {names}, updated=? WHERE id=?",
                                 [*fields.values(), time.time(), job_id])
                self._db.commit()

    def mark_interrupted(self) -> int:
        """Call once at startup: anything left queued/running was cut off."""
        with self._lock:
            cur = self._db.execute(
                "UPDATE jobs SET status='interrupted', finished=?, error='Uygulama kapandı' "
                "WHERE status IN ('queued','running')", (time.time(),))
            self._db.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._db.close()


class JobContext:
    def __init__(self, runner: "JobRunner", job: dict, cancel: threading.Event) -> None:
        self.id = job["id"]
        self.goal = job["goal"]
        self.payload = json.loads(job.get("payload") or "{}")
        self.cancel = cancel
        self._runner = runner
        self.checkpoint_data = json.loads(job.get("checkpoint") or "{}")

    def progress(self, message: str, fraction: float | None = None) -> None:
        self._runner.store.update_progress(self.id, fraction, message)
        self._runner.bus.publish("job.progress", job_id=self.id, message=message, progress=fraction)

    def checkpoint(self, data: dict) -> None:
        self.checkpoint_data = data
        self._runner.store.update_progress(self.id, checkpoint=data)

    def check(self) -> None:
        if self.cancel.is_set():
            raise JobCancelled()


class JobCancelled(Exception):
    pass


class JobRunner:
    def __init__(self, store: JobStore, bus: EventBus | None = None, limits: dict | None = None) -> None:
        self.store = store
        self.bus = bus or EventBus()
        self.limits = dict(DEFAULT_LIMITS, **(limits or {}))
        self._kinds: dict[str, Callable[[JobContext], str]] = {}
        self._events: dict[str, threading.Event] = {}
        self._running: dict[str, str] = {}  # job_id -> resource
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=sum(self.limits.values()), thread_name_prefix="job")
        self._closed = False

    def register_kind(self, kind: str, fn: Callable[[JobContext], str]) -> None:
        self._kinds[kind] = fn

    def submit(self, kind: str, goal: str, payload: dict | None = None, *, priority: int = 5,
               resource: str = "default") -> str:
        if kind not in self._kinds:
            raise KeyError(f"Bilinmeyen görev türü: {kind}")
        job_id = self.store.create(kind, goal, payload or {}, priority, resource)
        self.bus.publish("job.queued", job_id=job_id, goal=goal, kind=kind)
        self._dispatch()
        return job_id

    def resume(self, job_id: str) -> bool:
        if self.store.requeue(job_id):
            self.bus.publish("job.queued", job_id=job_id, resumed=True)
            self._dispatch()
            return True
        return False

    def cancel(self, job_id: str, reason: str = "Kullanıcı iptal etti") -> bool:
        with self._lock:
            event = self._events.get(job_id)
        job = self.store.get(job_id)
        if not job or job["status"] in TERMINAL:
            return False
        if event is not None:
            event.set()  # running: the worker observes it and kills child processes
        changed = self.store.set_status(job_id, "cancelled", error=reason)
        if changed:
            self.bus.publish("job.finished", job_id=job_id, status="cancelled", message=reason)
        return changed

    def cancel_all(self, reason: str = "Acil durdurma") -> int:
        active = self.store.list("queued") + self.store.list("running")
        return sum(1 for job in active if self.cancel(job["id"], reason))

    def _dispatch(self) -> None:
        with self._lock:
            if self._closed:
                return
            queued = sorted(self.store.list("queued", limit=500), key=lambda j: (j["priority"], j["created"]))
            for job in queued:
                resource = job["resource"] if job["resource"] in self.limits else "default"
                in_use = sum(1 for r in self._running.values() if r == resource)
                if in_use >= self.limits[resource] or job["id"] in self._running:
                    continue
                self._running[job["id"]] = resource
                self._events[job["id"]] = threading.Event()
                self._pool.submit(self._run, job)

    def _run(self, job: dict) -> None:
        job_id = job["id"]
        event = self._events[job_id]
        try:
            if not self.store.set_status(job_id, "running"):
                return  # cancelled while queued
            self.bus.publish("job.started", job_id=job_id, goal=job["goal"])
            ctx = JobContext(self, job, event)
            result = run_with_cancel(event, self._kinds[job["kind"]], ctx)
            if event.is_set():
                raise JobCancelled()
            if self.store.set_status(job_id, "completed", result=str(result or "")[:4000], progress=1.0):
                self.bus.publish("job.finished", job_id=job_id, status="completed", message=str(result or "")[:300])
        except JobCancelled:
            self.store.set_status(job_id, "cancelled", error="İptal edildi")
        except Exception as exc:
            if event.is_set():
                self.store.set_status(job_id, "cancelled", error="İptal edildi")
            elif self.store.set_status(job_id, "failed", error=f"{type(exc).__name__}: {exc}"[:500]):
                self.bus.publish("job.finished", job_id=job_id, status="failed", message=str(exc)[:300])
        finally:
            with self._lock:
                self._running.pop(job_id, None)
                self._events.pop(job_id, None)
            self._dispatch()

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return  # second shutdown must not touch the already closed store
            self._closed = True
            for event in self._events.values():
                event.set()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.store.mark_interrupted()
