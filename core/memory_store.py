"""Scoped long-term memory (SQLite + FTS5).

Scopes never mix: ``global`` and ``project:<name>`` are separate namespaces and
``context_for`` only reads the scopes it is given.  Entries written by the
model are stored ``untrusted`` and are rendered with an explicit marker so the
prompt never presents them as verified user facts.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path

from .jobs import default_data_dir

MAX_VALUE = 1000
MAX_KEY = 80
_SCOPE_RE = re.compile(r"^(global|project:[\w .-]{1,60})$", re.UNICODE)


class MemoryStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else default_data_dir() / "memory.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(
            """CREATE TABLE IF NOT EXISTS mem(
                 id INTEGER PRIMARY KEY, scope TEXT, kind TEXT, key TEXT, value TEXT, source TEXT,
                 trust TEXT, created REAL, updated REAL, ttl REAL, UNIQUE(scope,key));
               CREATE VIRTUAL TABLE IF NOT EXISTS mem_fts USING fts5(key, value, tokenize='unicode61 remove_diacritics 2');"""
        )
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @staticmethod
    def _fold(text: str) -> str:
        """Search normal form: casefold, strip accents, Turkish dotless ı -> i."""
        text = unicodedata.normalize("NFKD", str(text).replace("İ", "i").replace("I", "ı").casefold())
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
        return text.replace("ı", "i")

    @staticmethod
    def _clean(text, limit: int) -> str:
        text = "".join(ch for ch in str(text or "") if ch in "\n\t" or ord(ch) >= 32)
        return " ".join(text.split())[:limit]

    def put(self, scope: str, key: str, value: str, *, kind: str = "note", source: str = "user",
            ttl_days: float | None = None) -> bool:
        if not _SCOPE_RE.match(scope or ""):
            raise ValueError("Geçersiz hafıza kapsamı.")
        key, value = self._clean(key, MAX_KEY), self._clean(value, MAX_VALUE)
        if not key or not value:
            raise ValueError("Anahtar ve değer boş olamaz.")
        trust = "trusted" if source == "user" else "untrusted"
        now = time.time()
        ttl = now + ttl_days * 86400 if ttl_days else None
        with self._lock:
            row = self._db.execute("SELECT id FROM mem WHERE scope=? AND key=?", (scope, key)).fetchone()
            if row:
                self._db.execute("UPDATE mem SET value=?,kind=?,source=?,trust=?,updated=?,ttl=? WHERE id=?",
                                 (value, kind, source, trust, now, ttl, row["id"]))
                self._db.execute("DELETE FROM mem_fts WHERE rowid=?", (row["id"],))
                rid = row["id"]
            else:
                rid = self._db.execute(
                    "INSERT INTO mem(scope,kind,key,value,source,trust,created,updated,ttl) VALUES(?,?,?,?,?,?,?,?,?)",
                    (scope, kind, key, value, source, trust, now, now, ttl)).lastrowid
            self._db.execute("INSERT INTO mem_fts(rowid,key,value) VALUES(?,?,?)",
                             (rid, self._fold(key), self._fold(value)))
            self._db.commit()
        return True

    def delete(self, scope: str, key: str) -> bool:
        with self._lock:
            row = self._db.execute("SELECT id FROM mem WHERE scope=? AND key=?", (scope, key)).fetchone()
            if not row:
                return False
            self._db.execute("DELETE FROM mem WHERE id=?", (row["id"],))
            self._db.execute("DELETE FROM mem_fts WHERE rowid=?", (row["id"],))
            self._db.commit()
            return True

    def purge_expired(self) -> int:
        with self._lock:
            ids = [r["id"] for r in self._db.execute("SELECT id FROM mem WHERE ttl IS NOT NULL AND ttl<?", (time.time(),))]
            for rid in ids:
                self._db.execute("DELETE FROM mem WHERE id=?", (rid,))
                self._db.execute("DELETE FROM mem_fts WHERE rowid=?", (rid,))
            self._db.commit()
        return len(ids)

    def list(self, scope: str, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM mem WHERE scope=? ORDER BY updated DESC LIMIT ?", (scope, limit))
            return [dict(r) for r in rows]

    def search(self, query: str, scopes=("global",), limit: int = 8) -> list[dict]:
        tokens = [t for t in re.findall(r"\w+", self._fold(query or ""), re.UNICODE) if len(t) >= 2][:8]
        if not tokens or not scopes:
            return []
        match = " OR ".join(f'"{t}"*' for t in tokens)
        marks = ",".join("?" for _ in scopes)
        with self._lock:
            rows = self._db.execute(
                f"SELECT m.* FROM mem_fts f JOIN mem m ON m.id=f.rowid WHERE mem_fts MATCH ? AND m.scope IN ({marks})"
                " AND (m.ttl IS NULL OR m.ttl>?) ORDER BY rank LIMIT ?",
                (match, *scopes, time.time(), limit)).fetchall()
        return [dict(r) for r in rows]

    def context_for(self, query: str, scopes=("global",), max_chars: int = 1200) -> str:
        lines, used = [], 0
        for item in self.search(query, scopes):
            mark = "" if item["trust"] == "trusted" else " (doğrulanmamış)"
            line = f"  [{item['scope']}] {item['key']}: {item['value']}{mark}"
            if used + len(line) > max_chars:
                break
            lines.append(line)
            used += len(line) + 1
        return ("[İLGİLİ HAFIZA]\n" + "\n".join(lines)) if lines else ""

    def pending(self, scopes, limit: int = 50) -> list[dict]:
        """Agent/model-written task summaries and learnings waiting for the user's decision."""
        scopes = list(scopes)
        if not scopes:
            return []
        marks = ",".join("?" for _ in scopes)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM mem WHERE scope IN ({marks}) AND trust='untrusted' AND kind IN ('task','learning')"
                " AND (ttl IS NULL OR ttl>?) ORDER BY updated DESC LIMIT ?", (*scopes, time.time(), limit)).fetchall()
        return [dict(r) for r in rows]

    def promote(self, scope: str, key: str) -> bool:
        """User approval: the entry becomes trusted and no longer expires."""
        with self._lock:
            cur = self._db.execute(
                "UPDATE mem SET trust='trusted', source='user-approved', ttl=NULL, updated=? WHERE scope=? AND key=?",
                (time.time(), scope, key))
            self._db.commit()
            return cur.rowcount > 0

    def migrate_from_json(self, json_path: Path) -> int:
        """Copy memory.json categories into the global scope. Non-destructive, idempotent."""
        try:
            data = json.loads(Path(json_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        count = 0
        for category in ("identity", "preferences", "projects", "notes"):
            bucket = data.get(category)
            if not isinstance(bucket, dict):
                continue
            for key, entry in bucket.items():
                value = entry.get("value") if isinstance(entry, dict) else entry
                if value:
                    try:
                        self.put("global", f"{category}/{key}", str(value), kind=category, source="user")
                        count += 1
                    except ValueError:
                        pass
        return count
