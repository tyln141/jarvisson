"""Monitor enumeration (index, primary, bounds, work area, DPI scale)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from .winutil import IS_WINDOWS, RECT, per_monitor_dpi, shcore, user32


@dataclass(frozen=True)
class Monitor:
    index: int  # 1-based, ordered left-to-right then top-to-bottom (stable)
    name: str
    primary: bool
    left: int
    top: int
    width: int
    height: int
    work_left: int
    work_top: int
    work_width: int
    work_height: int
    scale: float
    handle: int = 0

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains_point(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def describe(self) -> str:
        role = "birincil" if self.primary else "ikincil"
        return (f"Monitör {self.index} ({role}): {self.width}x{self.height} @ ({self.left},{self.top}), "
                f"ölçek %{round(self.scale * 100)}")


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]


_ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)


def list_monitors() -> list[Monitor]:
    if not IS_WINDOWS:
        return []
    found: list[Monitor] = []
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), _ENUMPROC, wintypes.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFOEXW)]

    def callback(hmon, _hdc, _rect, _lparam):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return True
        dpi_x, dpi_y = ctypes.c_uint(96), ctypes.c_uint(96)
        try:
            shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
        except Exception:
            pass
        m, w = info.rcMonitor, info.rcWork
        found.append(Monitor(0, info.szDevice, bool(info.dwFlags & 1), m.left, m.top, m.width, m.height,
                             w.left, w.top, w.width, w.height, round(dpi_x.value / 96, 2), int(hmon or 0)))
        return True

    with per_monitor_dpi():
        user32.EnumDisplayMonitors(None, None, _ENUMPROC(callback), 0)
    ordered = sorted(found, key=lambda mon: (mon.left, mon.top))
    return [Monitor(i + 1, *[getattr(mon, f) for f in
                             ("name", "primary", "left", "top", "width", "height", "work_left", "work_top",
                              "work_width", "work_height", "scale", "handle")])
            for i, mon in enumerate(ordered)]


def monitor_by_index(index: int, monitors: list[Monitor] | None = None) -> Monitor | None:
    return next((m for m in (monitors or list_monitors()) if m.index == int(index)), None)


def monitor_for_rect(left: int, top: int, right: int, bottom: int, monitors: list[Monitor]) -> Monitor | None:
    """Monitor with the largest overlap with the rectangle (center point as tiebreak)."""
    best, best_area = None, 0
    for mon in monitors:
        w = max(0, min(right, mon.right) - max(left, mon.left))
        h = max(0, min(bottom, mon.bottom) - max(top, mon.top))
        if w * h > best_area:
            best, best_area = mon, w * h
    if best is None:
        cx, cy = (left + right) // 2, (top + bottom) // 2
        best = next((m for m in monitors if m.contains_point(cx, cy)), None)
    return best
