"""Gemini Live token *observation* ledger (S1-06).

Scope is deliberately narrow:
* Reads ``LiveServerMessage.usage_metadata`` defensively (installed google-genai 2.34.0 types).
* Unknown values are ``None``/NULL, never 0; totals are never derived.
* BudgetManager counting (S2-03) is OFF unless ``JARVIS_LIVE_USAGE_MODE`` is set to
  ``cumulative`` or ``incremental``: the SDK does not document which one Live
  uses and it is NOT VERIFIED against a real session. Only prompt/response
  (+thoughts) are charged, never total.
* Never interrupts the voice session: no exception escapes ``observe``; writes happen on a
  background thread behind a bounded queue (oldest dropped and counted on overflow).
"""

from __future__ import annotations

import json
import os
import queue
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

FIELDS = ("prompt_token_count", "response_token_count", "total_token_count", "thoughts_token_count",
          "tool_use_prompt_token_count", "cached_content_token_count")
DETAIL_FIELDS = ("prompt_tokens_details", "response_tokens_details", "tool_use_prompt_tokens_details",
                 "cache_tokens_details")


def new_connection_id() -> str:
    return uuid.uuid4().hex


def _count(value: Any) -> int | None:
    """int (not bool) >= 0, else unknown."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _details(usage: Any, attr: str) -> dict[str, int] | None:
    items = getattr(usage, attr, None)
    if not isinstance(items, (list, tuple)):
        return None
    out: dict[str, int] = {}
    for item in items:
        count = _count(getattr(item, "token_count", None))
        modality = getattr(item, "modality", None)
        name = getattr(modality, "name", None) or (modality if isinstance(modality, str) else None)
        if count is not None and name:
            out[str(name)] = out.get(str(name), 0) + count
    return out or None


def parse_usage(usage: Any) -> dict | None:
    """Snapshot ``{"fields": {...}, "details": {...}}`` or None if nothing is known."""
    if usage is None:
        return None
    fields = {name: _count(getattr(usage, name, None)) for name in FIELDS}
    details = {}
    for attr in DETAIL_FIELDS:
        value = _details(usage, attr)
        if value:
            details[attr] = value
    if all(v is None for v in fields.values()) and not details:
        return None
    return {"fields": fields, "details": details}


def planner_tokens(usage: Any) -> tuple[int, int]:
    """(input, output) for the generate_content path. Thoughts are added to output only if known.

    Missing counts fall back to 0 here because ``LLMClient`` replaces 0 with its own estimate."""
    try:
        t_in = _count(getattr(usage, "prompt_token_count", None)) or 0
        t_out = _count(getattr(usage, "candidates_token_count", None)) or 0
        thoughts = _count(getattr(usage, "thoughts_token_count", None))
        if thoughts:
            t_out += thoughts
        return t_in, t_out
    except Exception:
        return 0, 0


MODES = ("cumulative", "incremental")
LIVE_MODEL_LABEL = "gemini-live"


def budget_mode() -> str | None:
    """How Live usage is counted against the budget; None = observe only (default).

    ``JARVIS_LIVE_USAGE_MODE`` must name the semantics explicitly. They are NOT verified
    against a real Live session, so nothing is assumed when it is unset or invalid."""
    value = os.environ.get("JARVIS_LIVE_USAGE_MODE", "").strip().lower()
    return value if value in MODES else None


def _in_out(snap: dict) -> tuple[int | None, int | None]:
    """(input, output); output = response (+ thoughts if known). No ``total``."""
    fields = snap["fields"]
    t_in = fields["prompt_token_count"]
    resp, thoughts = fields["response_token_count"], fields["thoughts_token_count"]
    if resp is None and thoughts is None:
        return t_in, None
    return t_in, (resp or 0) + (thoughts or 0)


def _delta(prev: int | None, cur: int | None) -> tuple[int, int | None]:
    """(tokens to add, new baseline) for a cumulative counter; a decrease is a reset."""
    if cur is None:
        return 0, prev
    if prev is None or cur < prev:
        return cur, cur
    return cur - prev, cur


class LiveUsageLedger:
    def __init__(self, path: Path | str, max_queue: int = 256, autostart: bool = True,
                 budget: Any = None,
                 mode_getter: Callable[[], str | None] = budget_mode) -> None:
        self.path = Path(path)
        self.budget = budget
        self._mode_getter = mode_getter
        self._baseline: dict[str, tuple[int | None, int | None]] = {}
        self.dropped = 0
        self.latest: dict | None = None
        self._queue: queue.Queue = queue.Queue(maxsize=max_queue)
        self._last: tuple[str | None, str | None] = (None, None)
        self._error: str | None = None
        self._logged_for: str | None = None
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        self._thread: threading.Thread | None = None
        if autostart:
            self._thread = threading.Thread(target=self._worker, name="live-usage", daemon=True)
            self._thread.start()

    # producer (event-loop thread) -------------------------------------------
    def observe(self, connection_id: str | None, response: Any,
                log: Callable[..., Any] | None = None) -> bool:
        """True if a new snapshot was queued. Never raises.

        Duplicate suppression compares only the previous snapshot of the connection.
        With ``incremental`` semantics two genuinely equal consecutive reports are
        indistinguishable from a re-sent one: the second is NOT counted (possible
        undercount / data loss, chosen over double counting). Unverified vs real SDK.
        """
        try:
            conn = connection_id or "unknown"
            self._report_error_once(conn, log)
            snap = parse_usage(getattr(response, "usage_metadata", None))
            if snap is None:
                return False
            fingerprint = json.dumps(snap, sort_keys=True)
            with self._lock:
                if self._last == (conn, fingerprint):
                    return False
                self._last = (conn, fingerprint)
                self.latest = dict(snap, connection_id=conn, ts=time.time())
                add = self._budget_tokens(conn, snap)
            self._enqueue((time.time(), conn, snap, add))
            return True
        except Exception:
            return False

    def _budget_tokens(self, conn: str, snap: dict) -> tuple[int, int] | None:
        """Tokens to add to the budget for this snapshot (caller holds the lock)."""
        mode = self._mode_getter() if self.budget is not None else None
        if mode not in MODES:
            return None
        t_in, t_out = _in_out(snap)
        if mode == "incremental":
            return t_in or 0, t_out or 0
        prev_in, prev_out = self._baseline.get(conn, (None, None))
        add_in, base_in = _delta(prev_in, t_in)
        add_out, base_out = _delta(prev_out, t_out)
        self._baseline[conn] = (base_in, base_out)
        return add_in, add_out

    def end_connection(self, connection_id: str | None) -> None:
        """Session closed: drop the cumulative baseline (no cross-session diffs)."""
        with self._lock:
            self._baseline.pop(connection_id or "unknown", None)
            if self._last[0] == (connection_id or "unknown"):
                self._last = (None, None)

    def _enqueue(self, item: tuple) -> None:
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except queue.Empty:
                pass
            self.dropped += 1
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                self.dropped += 1

    def _report_error_once(self, conn: str, log: Callable[..., Any] | None) -> None:
        if self._error and log is not None and self._logged_for != conn:
            self._logged_for = conn
            try:
                log(f"Live kullanım defteri yazılamadı: {self._error}", level="WARN")
            except Exception:
                pass

    # consumer (background thread) -------------------------------------------
    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                self._write(item)
            except Exception as exc:
                self._error = type(exc).__name__
            finally:
                self._queue.task_done()

    def _open(self) -> sqlite3.Connection:
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(str(self.path), check_same_thread=False)
            db.execute(
                "CREATE TABLE IF NOT EXISTS live_usage(ts REAL, connection_id TEXT, prompt_tokens INTEGER,"
                " response_tokens INTEGER, total_tokens INTEGER, thoughts_tokens INTEGER,"
                " tool_use_tokens INTEGER, cached_tokens INTEGER, details TEXT)")
            db.commit()
            self._db = db
        return self._db

    def _write(self, item: tuple) -> None:
        ts, conn, snap, add = item
        if add and self.budget is not None and (add[0] or add[1]):
            try:
                self.budget.record(LIVE_MODEL_LABEL, None, add[0], add[1])
            except Exception as exc:  # budget store closed/locked: keep ledger alive
                self._error = type(exc).__name__
        db = self._open()
        values = [snap["fields"][name] for name in FIELDS]
        db.execute(
            "INSERT INTO live_usage(ts, connection_id, prompt_tokens, response_tokens, total_tokens,"
            " thoughts_tokens, tool_use_tokens, cached_tokens, details) VALUES (?,?,?,?,?,?,?,?,?)",
            (ts, conn, *values, json.dumps(snap["details"], sort_keys=True) if snap["details"] else None))
        db.commit()

    def flush(self, timeout: float | None = None) -> bool:
        """Wait for queued writes: True if drained, False on timeout (still queued)."""
        if self._thread is None:
            return True
        if timeout is None:
            self._queue.join()
            return True
        deadline = time.monotonic() + timeout
        with self._queue.all_tasks_done:
            while self._queue.unfinished_tasks:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._queue.all_tasks_done.wait(remaining)
        return True

    def close(self) -> None:
        if self._thread is not None:
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            self._thread.join(timeout=2)
        if self._db is not None:
            try:
                self._db.close()
            except Exception:
                pass


# module-level singleton (lazy: nothing is created until a real snapshot arrives) ----------
_LEDGER: LiveUsageLedger | None = None
_LEDGER_LOCK = threading.Lock()
_LATEST: dict | None = None


def _ledger() -> LiveUsageLedger:
    global _LEDGER
    with _LEDGER_LOCK:
        if _LEDGER is None:
            from .jobs import default_data_dir
            _LEDGER = LiveUsageLedger(default_data_dir() / "jarvis.db")
        return _LEDGER


def end_connection(connection_id: str | None) -> None:
    if _LEDGER is not None:
        _LEDGER.end_connection(connection_id)


def observe(connection_id: str | None, response: Any,
            log: Callable[..., Any] | None = None, budget: Any = None) -> bool:
    """Single entry point used by the Live receive loop. Never raises, never blocks.

    ``budget`` (BudgetManager) is charged only if ``JARVIS_LIVE_USAGE_MODE`` is set.
    In ``incremental`` mode an identical consecutive snapshot is dropped, which
    can UNDERCOUNT genuine repeats (see ``LiveUsageLedger.observe``)."""
    global _LATEST
    try:
        from . import features
        if not features.is_enabled("live_usage"):
            return False
        # Parse first so that messages without usage never create the ledger/DB.
        if parse_usage(getattr(response, "usage_metadata", None)) is None:
            return False
        ledger = _ledger()
        if budget is not None:
            ledger.budget = budget
        queued = ledger.observe(connection_id, response, log)
        if ledger.latest is not None:
            _LATEST = ledger.latest
        return queued
    except Exception:
        return False


def latest_observation() -> dict | None:
    return _LATEST


def flush(timeout: float | None = None) -> bool:
    if _LEDGER is None:
        return True
    return _LEDGER.flush(timeout)


def reset_for_tests() -> None:
    global _LEDGER, _LATEST
    with _LEDGER_LOCK:
        if _LEDGER is not None:
            _LEDGER.close()
        _LEDGER, _LATEST = None, None
