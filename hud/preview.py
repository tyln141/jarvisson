"""Monitor preview with privacy controls (Tk-free, fully injectable).

* OFF by default; nothing is captured until the user turns it on for one monitor.
* The frame lives in memory only: it is never written to disk and never sent anywhere.
* It switches itself off after ``max_on_s`` without user activity, when the chosen monitor
  disappears, and on any capture error (only the error *type* is kept as the reason).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

DEFAULT_MAX_ON_S = 300.0

Frame = tuple[tuple[int, int], bytes]


def describe_monitor(monitor) -> str:
    role = "birincil" if monitor.primary else "ikincil"
    return f"{monitor.index} ({role}, {monitor.width}x{monitor.height})"


def mss_grabber(monitor) -> Frame:
    """Grab one monitor's pixels as (size, BGRA bytes). Imported lazily: mss is optional."""
    import mss

    with mss.mss() as sct:
        shot = sct.grab({"left": monitor.left, "top": monitor.top,
                         "width": monitor.width, "height": monitor.height})
    return (int(shot.size[0]), int(shot.size[1])), bytes(shot.bgra)


class PreviewController:
    def __init__(self, monitors_provider: Callable[[], list[Any]],
                 grabber: Callable[[Any], Frame] = mss_grabber, *,
                 clock: Callable[[], float] = time.monotonic,
                 max_on_s: float = DEFAULT_MAX_ON_S) -> None:
        self._monitors = monitors_provider
        self._grab = grabber
        self._clock = clock
        self.max_on_s = max_on_s
        self.enabled = False
        self.monitor_index = 1
        self.last_reason = ""
        self._last_touch = 0.0

    def _find(self, index: int):
        try:
            return next((m for m in self._monitors() if m.index == int(index)), None)
        except Exception:
            return None

    def enable(self, index: int) -> tuple[bool, str]:
        if self._find(index) is None:
            self.enabled = False
            self.last_reason = f"Monitör {index} bulunamadı."
            return False, self.last_reason
        self.monitor_index = int(index)
        self.enabled = True
        self.last_reason = ""
        self._last_touch = self._clock()
        return True, f"Önizleme açık (monitör {index})."

    def disable(self, reason: str = "") -> None:
        self.enabled = False
        self.last_reason = reason

    def touch(self) -> None:
        """User activity: restarts the idle timer."""
        self._last_touch = self._clock()

    def frame(self) -> Frame | None:
        if not self.enabled:
            return None
        if self._clock() - self._last_touch > self.max_on_s:
            self.disable("Önizleme zaman aşımıyla kapandı (hareketsizlik).")
            return None
        monitor = self._find(self.monitor_index)
        if monitor is None:
            self.disable(f"Monitör {self.monitor_index} kayboldu; önizleme kapatıldı.")
            return None
        try:
            return self._grab(monitor)
        except Exception as exc:  # never keep the raw message: it may contain paths
            self.disable(f"Önizleme alınamadı ({type(exc).__name__}); kapatıldı.")
            return None
