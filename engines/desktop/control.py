"""Safe desktop control (Phase 5.2).

Guarantees, enforced here and covered by tests with fake backends:
  * dry-run is the default; nothing is launched or sent unless ``dry_run=False``
  * programs start only from ``AppRegistry`` keys (never an arbitrary path or command)
  * before EVERY input the foreground window must belong to the expected program
    (and the expected monitor, if given); otherwise the run stops
  * a per-action ``expect`` (screen state before) and ``verify`` (result after) stop the run
    on mismatch instead of guessing
  * a cancel event is checked between actions
  * typed text is never written to the journal (only its length)
  * system-level hotkeys (Win key, Alt+F4, Ctrl+Alt+Del ...) are refused
"""

from __future__ import annotations

import ntpath
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from .apps import AppRegistry

BLOCKED_KEYS = {"win", "windows", "cmd", "super"}
BLOCKED_COMBOS = ({"alt", "f4"}, {"ctrl", "alt", "delete"}, {"ctrl", "alt", "del"}, {"ctrl", "shift", "esc"})
KINDS = ("click", "type", "hotkey")


class InputBackend(Protocol):
    def click(self, x: int, y: int) -> None: ...
    def type_text(self, text: str) -> None: ...
    def hotkey(self, *keys: str) -> None: ...


@dataclass
class Action:
    kind: str
    x: int = 0
    y: int = 0
    text: str = ""
    keys: tuple[str, ...] = ()
    label: str = ""
    expect: Callable[[], bool] | None = None  # screen must look like this BEFORE acting
    verify: Callable[[], bool] | None = None  # the action must have worked AFTER acting


@dataclass
class RunResult:
    status: str  # completed | dry_run | stopped | cancelled
    reason: str = ""
    done: int = 0
    journal: list[dict[str, Any]] = field(default_factory=list)


class _Stop(Exception):
    pass


def _blocked(keys: Sequence[str]) -> bool:
    lowered = {k.lower() for k in keys}
    return bool(lowered & BLOCKED_KEYS) or any(combo <= lowered for combo in BLOCKED_COMBOS)


class DesktopController:
    def __init__(self, registry: AppRegistry, backend: InputBackend, *,
                 list_windows: Callable[[], list[Any]],
                 launch: Callable[[str], bool] | None = None,
                 focus: Callable[[int], bool] | None = None,
                 cancel: threading.Event | None = None, dry_run: bool = True,
                 max_actions: int = 50, min_interval: float = 0.15,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.registry = registry
        self.backend = backend
        self.list_windows = list_windows
        self.launch_fn = launch
        self.focus_fn = focus
        self.cancel = cancel or threading.Event()
        self.dry_run = dry_run
        self.max_actions = max_actions
        self.min_interval = min_interval
        self.sleep = sleep
        self.journal: list[dict[str, Any]] = []

    # ── helpers ─────────────────────────────────────────────────────────────
    def _log(self, kind: str, status: str, detail: str = "") -> None:
        self.journal.append({"t": time.time(), "kind": kind, "status": status, "detail": detail})

    def _result(self, status: str, reason: str = "", done: int = 0) -> RunResult:
        return RunResult(status, reason, done, list(self.journal))

    def _exe_name(self, app_key: str) -> str:
        app = self.registry.get(app_key)
        if app is None:
            raise _Stop(f"'{app_key}' kayıtlı/kurulu değil")
        return ntpath.basename(app.exe_path).lower()

    def _foreground(self) -> Any | None:
        return next((w for w in self.list_windows() if w.foreground), None)

    def _ensure_target(self, exe: str, monitor: int | None) -> None:
        def owned(w: Any) -> bool:
            return str(w.process).lower() == exe

        front = self._foreground()
        if front is None or not owned(front):
            candidates = [w for w in self.list_windows() if owned(w)]
            if not candidates or self.focus_fn is None:
                raise _Stop(f"{exe} penceresi bulunamadı veya ön planda değil")
            self.focus_fn(candidates[0].hwnd)
            front = self._foreground()
            if front is None or not owned(front):
                raise _Stop(f"{exe} penceresi öne getirilemedi; girdi gönderilmedi")
        if front.minimized:
            raise _Stop(f"{exe} penceresi simge durumunda")
        if monitor is not None and front.monitor != monitor:
            raise _Stop(f"{exe} beklenen monitörde değil (olan: {front.monitor}, beklenen: {monitor})")

    # ── launch ──────────────────────────────────────────────────────────────
    def launch(self, app_key: str) -> RunResult:
        self.journal = []
        try:
            app = self.registry.get(app_key)
            if app is None:
                raise _Stop(f"'{app_key}' kayıtlı/kurulu değil")
            if self.dry_run:
                self._log("launch", "planned", app.key)
                return self._result("dry_run", f"{app.name} başlatılacaktı")
            if self.launch_fn is None or not self.launch_fn(app.exe_path):
                raise _Stop(f"{app.name} başlatılamadı")
            self._log("launch", "ok", app.key)
            return self._result("completed", f"{app.name} başlatıldı")
        except _Stop as stop:
            self._log("launch", "stopped", str(stop))
            return self._result("stopped", str(stop))

    # ── actions ─────────────────────────────────────────────────────────────
    def _validate(self, action: Action) -> None:
        if action.kind not in KINDS:
            raise _Stop(f"Desteklenmeyen eylem: {action.kind}")
        if action.kind == "hotkey" and (not action.keys or _blocked(action.keys)):
            raise _Stop("Bu kısayol güvenlik nedeniyle engellendi")
        if action.kind == "type" and not action.text:
            raise _Stop("Yazılacak metin boş")

    def _perform(self, action: Action) -> None:
        if action.kind == "click":
            self.backend.click(action.x, action.y)
        elif action.kind == "type":
            self.backend.type_text(action.text)
        else:
            self.backend.hotkey(*action.keys)

    def run(self, app_key: str, actions: Sequence[Action], *, monitor: int | None = None) -> RunResult:
        self.journal = []
        done = 0
        try:
            if len(actions) > self.max_actions:
                raise _Stop(f"Eylem sayısı sınırı aşıldı ({len(actions)} > {self.max_actions})")
            exe = self._exe_name(app_key)
            for action in actions:  # validate everything before the first input
                self._validate(action)
            for action in actions:
                if self.cancel.is_set():
                    self._log(action.kind, "cancelled")
                    return self._result("cancelled", "Kullanıcı iptal etti", done)
                detail = f"len={len(action.text)}" if action.kind == "type" else (
                    "+".join(action.keys) if action.kind == "hotkey" else f"{action.x},{action.y}")
                if self.dry_run:
                    self._log(action.kind, "planned", detail)
                    done += 1
                    continue
                if action.expect is not None and not action.expect():
                    raise _Stop(f"Beklenen ekran durumu yok: {action.label or action.kind}")
                self._ensure_target(exe, monitor)
                try:
                    self._perform(action)
                except Exception as exc:
                    raise _Stop(f"Giriş gönderilemedi ({type(exc).__name__})") from exc
                if action.verify is not None and not action.verify():
                    self._log(action.kind, "unverified", detail)
                    raise _Stop(f"Eylem doğrulanamadı: {action.label or action.kind}")
                self._log(action.kind, "ok", detail)
                done += 1
                self.sleep(self.min_interval)
            return self._result("dry_run" if self.dry_run else "completed", "", done)
        except _Stop as stop:
            self._log("run", "stopped", str(stop))
            return self._result("stopped", str(stop), done)


# ── real backends (lazy; never imported by tests) ──────────────────────────
class PyAutoGuiBackend:
    def __init__(self) -> None:
        import pyautogui
        pyautogui.FAILSAFE = True  # mouse to a corner aborts
        pyautogui.PAUSE = 0.05
        self._pg = pyautogui

    def click(self, x: int, y: int) -> None:
        self._pg.click(x, y)

    def type_text(self, text: str) -> None:
        self._pg.write(text, interval=0.02)

    def hotkey(self, *keys: str) -> None:
        self._pg.hotkey(*keys)


def real_launch(path: str) -> bool:
    import subprocess
    try:
        subprocess.Popen([path], close_fds=True)  # noqa: S603 - no shell; path is a registry-trusted exe
        return True
    except OSError:
        return False
