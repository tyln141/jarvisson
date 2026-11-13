"""Persistent history of finished tool tasks (SQLite, bounded, redacted).

Only terminal records are written (completed / failed / cancelled). Arguments reach this
module already redacted by ``TaskManager``; the error text is redacted again here.
A failing store never affects execution: the manager swallows every write error.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .redaction import redact


class TaskHistory:
    def __init__(self, path: Path | str, max_rows: int = 5000) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_rows = max(10, int(max_rows))
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS tool_history(task_id TEXT PRIMARY KEY, tool TEXT,"
            " args TEXT, status TEXT, error TEXT, created REAL, finished REAL)")
        self._db.commit()

    def record(self, task: dict[str, Any]) -> None:
        error = redact(str(task.get("error") or ""), max_str=240)
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO tool_history VALUES(?,?,?,?,?,?,?)",
                (task["task_id"], task["tool_name"],
                 json.dumps(task.get("args") or {}, ensure_ascii=False, default=str),
                 task["status"], error, task.get("created_at"), task.get("finished_at")))
            self._db.execute(
                "DELETE FROM tool_history WHERE rowid NOT IN"
                " (SELECT rowid FROM tool_history ORDER BY rowid DESC LIMIT ?)",
                (self.max_rows,))
            self._db.commit()

    def recent(self, limit: int = 50, status: str | None = None,
               tool: str | None = None) -> list[dict[str, Any]]:
        query, args = "SELECT * FROM tool_history", []
        clauses = []
        if status:
            clauses.append("status=?")
            args.append(status)
        if tool:
            clauses.append("tool=?")
            args.append(tool)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY rowid DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            rows = self._db.execute(query, args).fetchall()
        return [{"task_id": r["task_id"], "tool": r["tool"], "args": json.loads(r["args"] or "{}"),
                 "status": r["status"], "error": r["error"], "created": r["created"],
                 "finished": r["finished"]} for r in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()
