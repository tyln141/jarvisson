"""UI-only offline test mode: opt-in only, no key/audio/network, closes cleanly."""

import socket
import sys
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app_config
from core import secure_storage
from hud import ui_only


def pump(root, seconds, until=None):
    end = time.time() + seconds
    while time.time() < end:
        try:
            root.update()
        except tk.TclError:
            return
        if until and until():
            return
        time.sleep(0.02)


class FlagTests(unittest.TestCase):
    def test_refuses_without_explicit_flag(self):
        with patch.object(ui_only, "UiOnlySession") as session:
            self.assertEqual(ui_only.main([]), 2)
            self.assertEqual(ui_only.main(["--other"]), 2)
        session.assert_not_called()

    def test_normal_entry_point_does_not_import_ui_only(self):
        source = (Path(__file__).resolve().parents[1] / "main.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("ui_only", source)


class UiOnlySessionTests(unittest.TestCase):
    def setUp(self):
        self.session = ui_only.UiOnlySession()
        self.addCleanup(self.session.stop)

    def start(self) -> Any:
        key_reads = []

        def forbidden(*args, **kwargs):
            key_reads.append(args)
            raise AssertionError("saved config/API key must not be read")

        self.key_reads = key_reads
        # The secret layer is where the encrypted API key would be decrypted/written.
        patches = [
            patch.object(app_config, "load_secret", forbidden),
            patch.object(app_config, "save_secret", forbidden),
            patch.object(secure_storage, "load_secret", forbidden),
            patch.object(secure_storage, "save_secret", forbidden),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        try:
            return self.session.start()
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")

    def test_opens_control_center_without_key_or_audio(self):
        ui, center = self.start()
        self.addCleanup(lambda: self._destroy(ui))
        pump(ui.root, 0.3)
        self.assertEqual(self.key_reads, [])
        self.assertEqual(ui.root.state(), "withdrawn")
        self.assertEqual(center.win.state(), "normal")
        self.assertIn("UI-ONLY TEST", center.win.title())
        self.assertIsInstance(ui.sound, ui_only._NullSound)
        self.assertIsNone(ui._setup_window)  # no API-key form
        self.assertFalse(hasattr(ui, "bg"))  # no legacy Voice Core visual
        self.assertIn(ui_only.BANNER, list(center.vm.chat))

    def test_network_is_blocked(self):
        ui, _center = self.start()
        self.addCleanup(lambda: self._destroy(ui))
        with self.assertRaises(OSError):
            socket.create_connection(("example.com", 80), timeout=1)
        with self.assertRaises(OSError):
            socket.socket().connect(("127.0.0.1", 9))

    def test_controls_are_inert_but_responsive(self):
        ui, center = self.start()
        self.addCleanup(lambda: self._destroy(ui))
        center.on_mute()
        self.assertTrue(ui.muted)
        center.entry.insert(0, "merhaba")
        center._submit()
        pump(ui.root, 0.2)
        self.assertTrue(any("komut gönderilmedi" in line for line in center.vm.chat))

    def test_closing_window_shuts_down_cleanly(self):
        ui, center = self.start()
        self.addCleanup(lambda: self._destroy(ui))
        pump(ui.root, 0.2)
        handler = center.win.protocol("WM_DELETE_WINDOW")
        center.win.tk.call(handler)
        self.assertTrue(ui._shutdown_requested)
        pump(ui.root, 3.0, until=lambda: not self._alive(ui))
        self.assertFalse(self._alive(ui))
        for thread in threading.enumerate():
            if thread.name == "JarvisShutdown":
                thread.join(2)
                self.assertFalse(thread.is_alive())

    @staticmethod
    def _alive(ui) -> bool:
        try:
            return bool(ui.root.winfo_exists())
        except tk.TclError:
            return False

    @staticmethod
    def _destroy(ui):
        try:
            ui.root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    unittest.main()
