"""Cancellable subprocess runner (no shell). Killing is real: the process tree dies."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from dataclasses import dataclass

from core.cancel import current_cancel_event


@dataclass
class ProcResult:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True, timeout=10, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        proc.kill()
    except Exception:
        pass


def run_cancellable(
    argv: list[str],
    *,
    timeout: float = 60,
    cwd: str | None = None,
    env: dict | None = None,
    cancel_event: threading.Event | None = None,
    poll: float = 0.05,
) -> ProcResult:
    event = cancel_event or current_cancel_event()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env, shell=False,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", creationflags=flags,
    )
    out: list[str] = []
    err: list[str] = []
    readers = [
        threading.Thread(target=lambda s, b: b.append(s.read()), args=(proc.stdout, out), daemon=True),
        threading.Thread(target=lambda s, b: b.append(s.read()), args=(proc.stderr, err), daemon=True),
    ]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout
    timed_out = cancelled = False
    while proc.poll() is None:
        if event is not None and event.is_set():
            cancelled = True
            break
        if time.monotonic() >= deadline:
            timed_out = True
            break
        time.sleep(poll)
    if cancelled or timed_out:
        _kill_tree(proc)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    for reader in readers:
        reader.join(timeout=2)
    for stream in (proc.stdout, proc.stderr):
        try:
            stream.close()
        except Exception:
            pass
    return ProcResult(proc.returncode, "".join(out), "".join(err), timed_out, cancelled)
