"""Declarative expected-state / post-action checks for desktop actions (Phase 5.2).

They read only window metadata and the file system: no screenshots, no model calls.
A check returns False (never raises) so the controller stops instead of guessing.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

MTIME_TOLERANCE = 2.0


def title_check(list_windows: Callable[[], list[Any]], text: str, *, polls: int = 5, delay: float = 0.4,
                sleep: Callable[[float], None] = time.sleep) -> Callable[[], bool]:
    """True once the FOREGROUND window title contains ``text`` (case-insensitive)."""
    needle = text.casefold()

    def check() -> bool:
        for attempt in range(max(1, polls)):
            try:
                front = next((w for w in list_windows() if w.foreground), None)
            except Exception:
                front = None
            if front is not None and needle in str(front.title).casefold():
                return True
            if attempt < polls - 1:
                sleep(delay)
        return False

    return check


def file_check(path: str, *, polls: int = 10, delay: float = 0.5,
               sleep: Callable[[float], None] = time.sleep) -> Callable[[], bool]:
    """True once ``path`` exists, is non-empty and was written after this check was created."""
    built_at = time.time()
    target = Path(path)

    def check() -> bool:
        for attempt in range(max(1, polls)):
            try:
                stat = target.stat()
                if target.is_file() and stat.st_size > 0 and stat.st_mtime >= built_at - MTIME_TOLERANCE:
                    return True
            except OSError:
                pass
            if attempt < polls - 1:
                sleep(delay)
        return False

    return check
