"""Small Win32 helpers (ctypes only, no pywin32 dependency)."""

from __future__ import annotations

import contextlib
import ctypes
import os
from ctypes import wintypes

IS_WINDOWS = os.name == "nt"
user32 = ctypes.WinDLL("user32", use_last_error=True) if IS_WINDOWS else None
shcore = ctypes.WinDLL("shcore", use_last_error=True) if IS_WINDOWS else None
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True) if IS_WINDOWS else None

_PER_MONITOR_V2 = ctypes.c_void_p(-4)


@contextlib.contextmanager
def per_monitor_dpi():
    """Make *this thread* per-monitor DPI aware so coordinates are physical pixels.
    Per-thread only: the Tk UI thread is unaffected."""
    previous = None
    if IS_WINDOWS:
        try:
            user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            previous = user32.SetThreadDpiAwarenessContext(_PER_MONITOR_V2)
        except Exception:
            previous = None
    try:
        yield
    finally:
        if previous:
            try:
                user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(previous))
            except Exception:
                pass


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top
