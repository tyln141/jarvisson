"""CPU / RAM / GPU / VRAM sampling for the HUD, off the Tk thread.

A daemon thread samples on an interval and caches the last reading; the UI only ever
reads that cache, so a slow ``nvidia-smi`` can never freeze the window. Unknown values
are ``None`` (shown as "bilinmiyor"), never zero.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

UNKNOWN: dict[str, Any] = {"cpu": None, "ram_percent": None, "ram_used_gb": None,
                           "ram_total_gb": None, "gpus": [], "stale": False, "sampled": False}


def system_reading() -> dict[str, Any]:
    """Real reading via psutil / nvidia-smi (existing telemetry helpers)."""
    import psutil

    from engines.system.telemetry import read_gpus

    mem = psutil.virtual_memory()
    return {
        "cpu": psutil.cpu_percent(None), "ram_percent": mem.percent,
        "ram_used_gb": mem.used / 2**30, "ram_total_gb": mem.total / 2**30,
        "gpus": [{"name": g.name, "util": g.util, "mem_used": g.mem_used,
                  "mem_total": g.mem_total} for g in read_gpus()],
    }


class ResourceSampler:
    def __init__(self, provider: Callable[[], dict[str, Any]] = system_reading,
                 interval_s: float = 2.0) -> None:
        self._provider = provider
        self.interval_s = interval_s
        self._lock = threading.Lock()
        self._latest: dict[str, Any] = dict(UNKNOWN)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def latest(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._latest, gpus=list(self._latest["gpus"]))

    def sample_once(self) -> None:
        try:
            reading = self._provider()
        except Exception:
            with self._lock:  # keep the last good values, flag them as old
                self._latest["stale"] = True
            return
        with self._lock:
            self._latest = dict(UNKNOWN, **reading, stale=False, sampled=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.sample_once()
            self._stop.wait(self.interval_s)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="hud-resources", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=1.0)  # a stuck provider is a daemon: never hold shutdown
        self._thread = None


def format_resources(reading: dict[str, Any]) -> str:
    if reading.get("cpu") is None:
        return "CPU bilinmiyor | RAM bilinmiyor | GPU bilinmiyor"
    parts = [f"CPU %{reading['cpu']:.0f}",
             f"RAM %{reading['ram_percent']:.0f} "
             f"({reading['ram_used_gb']:.1f}/{reading['ram_total_gb']:.1f} GB)"]
    gpus = reading.get("gpus") or []
    if gpus:
        parts += [f"GPU {g['name']} %{g['util']:.0f}, VRAM {g['mem_used']:.0f}/{g['mem_total']:.0f} MB"
                  for g in gpus]
    else:
        parts.append("GPU yok/okunamadı")
    text = " | ".join(parts)
    return text + (" (eski veri)" if reading.get("stale") else "")
