"""Safe one-way migration of the legacy ``memory.json`` into the SQLite memory store.

* the JSON file is backed up (byte-identical, verified) before anything is read into the store
* existing store entries are never overwritten, so edits and deletions made in the store stick
* an unchanged source is not migrated again (marker holds the source hash)
* a corrupt or missing source changes nothing; the legacy file is never modified or deleted
* WhatsApp contacts are not copied (they stay in their protected legacy bucket)
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from .memory_store import MemoryStore

CATEGORIES = ("identity", "preferences", "projects", "notes")
MARKER = "memory_migration.json"


@dataclass
class MigrationReport:
    status: str  # migrated | unchanged | no_source | corrupt_source
    migrated: int = 0
    skipped_existing: int = 0
    backup: Path | None = None


def _marker_hash(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("hash", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def migrate(store: MemoryStore, json_path: Path | str, data_dir: Path | str, *,
            now=time.time) -> MigrationReport:
    source, data = Path(json_path), Path(data_dir)
    try:
        raw = source.read_bytes()
    except OSError:
        return MigrationReport("no_source")
    digest = hashlib.sha256(raw).hexdigest()
    marker = data / MARKER
    if _marker_hash(marker) == digest:
        return MigrationReport("unchanged")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return MigrationReport("corrupt_source")
    if not isinstance(parsed, dict):
        return MigrationReport("corrupt_source")

    backup_dir = data / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"memory-{int(now() * 1000)}.json"
    backup.write_bytes(raw)
    if hashlib.sha256(backup.read_bytes()).hexdigest() != digest:
        backup.unlink(missing_ok=True)
        raise OSError("Yedek doğrulanamadı; geçiş yapılmadı.")

    existing = {row["key"] for row in store.list("global", 100_000)}
    report = MigrationReport("migrated", backup=backup)
    for category in CATEGORIES:
        bucket = parsed.get(category)
        if not isinstance(bucket, dict):
            continue
        for key, entry in bucket.items():
            value = entry.get("value") if isinstance(entry, dict) else entry
            if not value:
                continue
            full = f"{category}/{key}"
            if full in existing:
                report.skipped_existing += 1
                continue
            try:
                store.put("global", full, str(value), kind=category, source="user")
                report.migrated += 1
            except ValueError:
                continue
    marker.write_text(json.dumps({"hash": digest, "at": now(), "migrated": report.migrated}), encoding="utf-8")
    return report
