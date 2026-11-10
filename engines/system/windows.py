"""Top-level window listing and control (focus / move to monitor / close)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

import psutil

from .monitors import Monitor, list_monitors, monitor_by_index, monitor_for_rect
from .winutil import IS_WINDOWS, RECT, dwmapi, per_monitor_dpi, user32

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
SW_RESTORE, SW_MAXIMIZE = 9, 3
WM_CLOSE = 0x0010
DWMWA_CLOAKED = 14
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    process: str
    left: int
    top: int
    width: int
    height: int
    monitor: int  # 1-based, 0 = unknown
    minimized: bool
    foreground: bool

    def describe(self) -> str:
        state = " (simge durumunda)" if self.minimized else (" (aktif)" if self.foreground else "")
        return f"[{self.hwnd}] {self.process}: {self.title[:70]} — monitör {self.monitor}{state}"


_ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _setup() -> None:
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.EnumWindows.argtypes = [_ENUMPROC, wintypes.LPARAM]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.IsWindow.argtypes = [wintypes.HWND]


def _process_name(pid: int) -> str:
    try:
        return psutil.Process(pid).name()
    except (psutil.Error, OSError):
        return "?"


def _is_cloaked(hwnd) -> bool:
    value = ctypes.c_int(0)
    try:
        dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        return False
    return value.value != 0


def list_windows(include_minimized: bool = True) -> list[WindowInfo]:
    if not IS_WINDOWS:
        return []
    _setup()
    monitors = list_monitors()
    windows: list[WindowInfo] = []
    with per_monitor_dpi():
        foreground = user32.GetForegroundWindow() or 0

        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW or _is_cloaked(hwnd):
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            minimized = bool(user32.IsIconic(hwnd))
            if minimized and not include_minimized:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            mon = monitor_for_rect(rect.left, rect.top, rect.right, rect.bottom, monitors)
            windows.append(WindowInfo(int(hwnd), buffer.value, pid.value, _process_name(pid.value), rect.left, rect.top,
                                      rect.width, rect.height, mon.index if mon else 0, minimized,
                                      int(hwnd) == int(foreground)))
            return True

        user32.EnumWindows(_ENUMPROC(callback), 0)
    return windows


def find_windows(query: str, windows: list[WindowInfo] | None = None) -> list[WindowInfo]:
    needle = (query or "").strip().casefold()
    if not needle:
        return []
    if needle.isdigit():
        return [w for w in (windows or list_windows()) if w.hwnd == int(needle)]
    return [w for w in (windows or list_windows()) if needle in w.title.casefold() or needle in w.process.casefold()]


def focus_window(hwnd: int) -> bool:
    """Bring a window to the foreground. Windows may refuse; verify and say so."""
    _setup()
    if not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    return int(user32.GetForegroundWindow() or 0) == int(hwnd)


def move_window_to_monitor(hwnd: int, monitor_index: int, maximize: bool = False) -> str:
    _setup()
    monitors = list_monitors()
    target = monitor_by_index(monitor_index, monitors)
    if target is None:
        return f"Hata: Monitör {monitor_index} yok (mevcut: {', '.join(str(m.index) for m in monitors)})."
    if not user32.IsWindow(hwnd):
        return "Hata: Pencere bulunamadı."
    with per_monitor_dpi():
        user32.ShowWindow(hwnd, SW_RESTORE)
        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        source = monitor_for_rect(rect.left, rect.top, rect.right, rect.bottom, monitors) or target
        # keep the relative position/size inside the work area, clamped to the target's work area
        rel_x = (rect.left - source.work_left) / max(1, source.work_width)
        rel_y = (rect.top - source.work_top) / max(1, source.work_height)
        width = min(rect.width, target.work_width)
        height = min(rect.height, target.work_height)
        x = target.work_left + int(max(0.0, min(rel_x, 1 - width / target.work_width)) * target.work_width)
        y = target.work_top + int(max(0.0, min(rel_y, 1 - height / target.work_height)) * target.work_height)
        ok = user32.SetWindowPos(hwnd, None, x, y, width, height, SWP_NOZORDER | SWP_NOACTIVATE)
        if maximize:
            user32.ShowWindow(hwnd, SW_MAXIMIZE)
    return f"Pencere monitör {target.index}'e taşındı." if ok else "Hata: Pencere taşınamadı (yönetici penceresi olabilir)."


def close_window(hwnd: int) -> bool:
    """Polite close (WM_CLOSE) — the app may prompt to save. Never kills the process."""
    _setup()
    return bool(user32.IsWindow(hwnd) and user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))
