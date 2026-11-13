"""UI-only test mode: open just the blue Control Center, fully offline.

Purpose: let a person check the window on one or two monitors and its close
behaviour without a Gemini key. Nothing here starts the Voice Engine, Gemini
Live, microphone/speaker, wake-gesture detector, weather refresh or any network
call, and it never reads or writes the saved API key or the real JARVIS data.

It only runs when explicitly asked::

    python -m hud.ui_only --ui-only-test

The normal application path (``main.py``) does not import this module.
"""

from __future__ import annotations

import socket
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

FLAG = "--ui-only-test"
BANNER = "[UI-ONLY TEST] Çevrimdışı mod: ses, Gemini, ağ ve API anahtarı kullanılmıyor."


class _NullSound:
    """Stands in for SoundManager so no ambient/effect subprocess is ever spawned."""

    def get_volume(self) -> float:
        return 0.0

    def __getattr__(self, _name):
        return lambda *args, **kwargs: None


def _blocked_network(*_args, **_kwargs):
    raise OSError("UI-only test modu: ağ erişimi kapalı")


class UiOnlySession:
    """Holds the patches for the lifetime of the test window."""

    def __init__(self) -> None:
        self.ui = None
        self.center = None
        self._patches: list = []
        self._tmp = tempfile.TemporaryDirectory(prefix="jarvis-ui-only-")
        self.runtime = None

    def start(self):
        import app_config
        import ui as ui_module
        from core import runtime as runtime_mod
        from core.tool_registry import ToolRegistry
        from engines.system.monitors import list_monitors
        from hud.control_center import ControlCenter
        from hud.viewmodel import HudViewModel

        self._patches = [
            patch.object(
                ui_module, "has_gemini_api_key", lambda: True
            ),  # never reads the key
            patch.object(
                ui_module, "load_app_config", lambda: {}
            ),  # never reads config
            patch.object(ui_module, "SoundManager", _NullSound),  # no audio subprocess
            # Lazy readers (feature flags, profile city) use app_config; give them
            # defaults so the encrypted config / API key is never decrypted here.
            patch.object(
                app_config, "get_app_config_value", lambda _key, default=None: default
            ),
            patch.object(app_config, "load_app_config", lambda: {}),
            patch.object(socket.socket, "connect", _blocked_network),
            patch.object(socket.socket, "connect_ex", _blocked_network),
            patch.object(socket, "create_connection", _blocked_network),
            patch.object(socket, "getaddrinfo", _blocked_network),
        ]
        for p in self._patches:
            p.start()

        data_dir = Path(self._tmp.name)

        def offline_backend(*_a, **_k):
            raise RuntimeError("UI-only test modu: model çağrısı kapalı")

        self.runtime = runtime_mod.build_runtime(
            ToolRegistry(),
            project_dir=data_dir,
            data_dir=data_dir / "data",
            backend=offline_backend,
        )
        ui: Any = ui_module.JarvisUI(visual=False)
        ui.on_shutdown = lambda: None  # no Voice Engine to stop
        ui.on_stop_command = lambda: ui.write_log(
            "SYS: UI-only test modu: durdurulacak ses yok."
        )
        ui.on_text_command = lambda text: ui.write_log(
            f"SYS: UI-only test modu: komut gönderilmedi ({text[:40]})."
        )
        workspace = SimpleNamespace(roots=lambda: [], add_root=lambda folder: folder)
        center = ControlCenter(
            ui.root,
            HudViewModel(self.runtime, ui, workspace),
            on_command=ui.on_text_command,
            on_stop=ui.on_stop_command,
            on_mute=ui._toggle_mute,
            on_pause=ui._toggle_pause,
            on_connect_project=lambda folder: (
                "SYS: UI-only test modu: proje bağlanmadı."
            ),
            monitors_provider=list_monitors,
            on_close=ui._shutdown,
        )
        center.win.title("JARVIS — Kontrol Merkezi [UI-ONLY TEST]")
        ui.control_center = center
        ui.__dict__.setdefault("log_listeners", []).append(center.add_chat)
        ui.write_log(BANNER)
        self.ui, self.center = ui, center
        return ui, center

    def stop(self) -> None:
        for p in reversed(self._patches):
            try:
                p.stop()
            except RuntimeError:
                pass
        self._patches = []
        if self.runtime is not None:
            self.runtime.close()
            self.runtime = None
        try:
            self._tmp.cleanup()
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if FLAG not in args:
        print(
            "UI-only test modu yalnızca açık bayrakla çalışır: "
            f"python -m hud.ui_only {FLAG}"
        )
        return 2
    session = UiOnlySession()
    try:
        ui, _center = session.start()
        print(BANNER)
        print("Pencereyi kapatınca uygulama kapanır.")
        ui.root.mainloop()
    finally:
        session.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
