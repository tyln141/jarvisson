"""Single-window architecture: the blue Control Center is the only visible window.

No real Gemini, microphone, OAuth or network. Sound and API-key lookups are mocked.
"""

import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ui as ui_module
from hud.control_center import ControlCenter
from hud.viewmodel import HudViewModel
from tests.test_hud import make_runtime


def pump(root, seconds: float, until=None) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            root.update()
        except tk.TclError:
            return
        if until and until():
            return
        time.sleep(0.02)


class SingleWindowBase(unittest.TestCase):
    def setUp(self):
        self.tk_created = []
        real_tk = tk.Tk

        def counting_tk(*args, **kwargs):
            root = real_tk(*args, **kwargs)
            self.tk_created.append(root)
            return root

        patches = [
            patch.object(ui_module.tk, "Tk", counting_tk),
            patch.object(ui_module, "has_gemini_api_key", return_value=True),
            patch.object(
                ui_module,
                "SoundManager",
                return_value=MagicMock(get_volume=lambda: 0.2),
            ),
        ]
        try:
            for p in patches:
                p.start()
                self.addCleanup(p.stop)
            self.ui: Any = ui_module.JarvisUI(visual=False)
        except tk.TclError as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        self.addCleanup(self._destroy_root)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.runtime = make_runtime(self.directory.name)
        self.addCleanup(self.runtime.close)

    def _destroy_root(self):
        try:
            self.ui.root.destroy()
        except tk.TclError:
            pass

    def make_center(self, **kwargs) -> ControlCenter:
        center = ControlCenter(
            self.ui.root,
            HudViewModel(self.runtime, self.ui),
            monitors_provider=lambda: [],
            **kwargs,
        )
        self.addCleanup(self._destroy_window, center.win)
        return center

    @staticmethod
    def _destroy_window(win):
        try:
            if win.winfo_exists():
                win.destroy()
        except tk.TclError:
            pass  # whole app already destroyed by the shutdown under test


class SingleWindowTests(SingleWindowBase):
    def test_only_one_tk_root_is_created(self):
        center = self.make_center()
        pump(self.ui.root, 0.1)
        self.assertEqual(len(self.tk_created), 1)
        self.assertIs(self.tk_created[0], self.ui.root)
        self.assertIs(center.win.master, self.ui.root)

    def test_legacy_voice_core_visual_is_not_built(self):
        for name in (
            "bg",
            "log_frame",
            "log_text",
            "_mute_canvas",
            "_pause_canvas",
            "_input_entry",
            "_settings_panel",
        ):
            self.assertFalse(hasattr(self.ui, name), name)
        self.assertEqual(self.ui.root.state(), "withdrawn")
        self.assertEqual(
            [w for w in self.ui.root.winfo_children() if isinstance(w, tk.Canvas)], []
        )

    def test_legacy_visual_builder_not_called_when_headless(self):
        with (
            patch.object(ui_module.JarvisUI, "_build_visual_surface") as build,
            patch.object(ui_module, "has_gemini_api_key", return_value=True),
        ):
            headless = ui_module.JarvisUI(visual=False)
            try:
                build.assert_not_called()
            finally:
                headless.root.destroy()

    def test_control_center_is_the_visible_main_window(self):
        center = self.make_center()
        pump(self.ui.root, 0.2)
        self.assertEqual(center.win.state(), "normal")
        self.assertTrue(center.win.winfo_viewable())
        self.assertEqual(self.ui.root.state(), "withdrawn")

    def test_voice_engine_control_callbacks_still_work(self):
        paused, stopped, texts = [], [], []
        self.ui.on_pause_toggle = paused.append
        self.ui.on_stop_command = lambda: stopped.append(1)
        self.ui.on_text_command = texts.append
        center: Any = self.make_center(
            on_command=self.ui.on_text_command,
            on_stop=self.ui.on_stop_command,
            on_mute=self.ui._toggle_mute,
            on_pause=self.ui._toggle_pause,
        )
        pump(self.ui.root, 0.1)
        center.on_mute()
        self.assertTrue(self.ui.muted)
        center.on_mute()
        self.assertFalse(self.ui.muted)
        center.on_pause()
        pump(self.ui.root, 1.0, until=lambda: paused)
        self.assertTrue(self.ui.paused)
        self.assertEqual(paused, [True])
        center.on_stop()
        self.assertEqual(stopped, [1])
        center.entry.insert(0, "merhaba")
        center._submit()
        self.assertEqual(texts, ["merhaba"])

    def test_log_reaches_control_center_without_legacy_widgets(self):
        center = self.make_center()
        self.ui.__dict__.setdefault("log_listeners", []).append(center.add_chat)
        self.ui.write_log("Siz: selam")
        self.assertIn("Siz: selam", list(center.vm.chat))
        self.assertEqual(self.ui.typing_queue.__len__(), 0)

    def test_worker_thread_ui_calls_are_marshalled_to_tk_thread(self):
        worker = threading.Thread(target=lambda: self.ui.set_state("SPEAKING"))
        worker.start()
        worker.join()
        self.assertNotEqual(
            self.ui._jarvis_state, "SPEAKING"
        )  # queued, not run on the worker
        pump(self.ui.root, 1.0, until=lambda: self.ui._jarvis_state == "SPEAKING")
        self.assertEqual(self.ui._jarvis_state, "SPEAKING")

    def test_wake_up_raises_control_center_not_hidden_root(self):
        center = self.make_center()
        self.ui.control_center = center  # main._open_control_center does this
        pump(self.ui.root, 0.2)
        center.win.iconify()
        pump(self.ui.root, 0.3, until=lambda: center.win.state() == "iconic")
        self.assertEqual(center.win.state(), "iconic")
        self.ui._wake_up_now()
        pump(self.ui.root, 1.0, until=lambda: center.win.state() == "normal")
        self.assertEqual(center.win.state(), "normal")
        self.assertEqual(self.ui.root.state(), "withdrawn")


class ShutdownTests(SingleWindowBase):
    def test_closing_control_center_triggers_controlled_shutdown(self):
        shutdown_calls = []
        self.ui.on_shutdown = lambda: shutdown_calls.append(1)
        center = self.make_center(on_close=self.ui._shutdown)
        pump(self.ui.root, 0.1)
        center.close()
        pump(self.ui.root, 1.0, until=lambda: shutdown_calls)
        self.assertEqual(shutdown_calls, [1])
        self.assertTrue(self.ui._shutdown_requested)
        self.ui.sound.stop_all.assert_called()

    def test_wm_delete_window_is_wired_to_shutdown(self):
        shutdown_calls = []
        self.ui.on_shutdown = lambda: shutdown_calls.append(1)
        center = self.make_center(on_close=self.ui._shutdown)
        handler = center.win.protocol("WM_DELETE_WINDOW")
        self.assertTrue(handler)
        center.win.tk.call(handler)
        pump(self.ui.root, 1.0, until=lambda: shutdown_calls)
        self.assertEqual(shutdown_calls, [1])

    def test_shutdown_leaves_no_worker_thread_or_window(self):
        self.ui.on_shutdown = lambda: None
        center = self.make_center(on_close=self.ui._shutdown)
        center.close()
        center.close()  # second close is a no-op, no second shutdown thread
        pump(self.ui.root, 3.0, until=lambda: not self._root_alive())
        self.assertFalse(
            self._root_alive(), "root/mainloop window must be destroyed after shutdown"
        )
        for thread in threading.enumerate():
            if thread.name == "JarvisShutdown":
                thread.join(2)
                self.assertFalse(thread.is_alive())
        self.ui.sound.stop_all.assert_called()
        # queued UI work after shutdown is dropped instead of piling up
        worker = threading.Thread(target=lambda: self.ui.set_state("ERROR"))
        worker.start()
        worker.join()
        self.assertTrue(self.ui._ui_queue.empty())

    def test_setup_window_close_without_key_shuts_down(self):
        self.ui._api_key_ready = False
        calls = []
        self.ui.on_shutdown = lambda: calls.append(1)
        self.ui._show_setup_ui()
        self.assertIsNotNone(self.ui._setup_window)
        self.ui._setup_window_closed()
        pump(self.ui.root, 1.0, until=lambda: calls)
        self.assertEqual(calls, [1])

    def _root_alive(self) -> bool:
        try:
            return bool(self.ui.root.winfo_exists())
        except tk.TclError:
            return False


class MainWiringTests(unittest.TestCase):
    def test_main_builds_headless_ui_when_control_center_enabled(self):
        import main

        created = {}

        class FakeUI:
            def __init__(self, visual=True):
                created["visual"] = visual
                self.root = SimpleNamespace(
                    mainloop=lambda: created.update(
                        mainloop=created.get("mainloop", 0) + 1
                    )
                )
                self.on_shutdown = None

        with (
            patch.object(main, "JarvisUI", FakeUI),
            patch.object(main.features, "is_enabled", return_value=True),
            patch.object(main.threading, "Thread", return_value=MagicMock()),
        ):
            main.main()
        self.assertIs(created["visual"], False)
        self.assertEqual(created["mainloop"], 1)

    def test_main_rollback_flag_restores_legacy_window(self):
        import main

        created = {}

        class FakeUI:
            def __init__(self, visual=True):
                created["visual"] = visual
                self.root = SimpleNamespace(mainloop=lambda: None)
                self.on_shutdown = None

        with (
            patch.object(main, "JarvisUI", FakeUI),
            patch.object(main.features, "is_enabled", return_value=False),
            patch.object(main.threading, "Thread", return_value=MagicMock()),
        ):
            main.main()
        self.assertIs(created["visual"], True)

    def test_open_control_center_passes_shutdown_as_on_close(self):
        import main

        ui = SimpleNamespace(
            root=object(),
            on_text_command=None,
            on_stop_command=None,
            _toggle_mute=lambda: None,
            _toggle_pause=lambda: None,
            _shutdown=MagicMock(),
        )
        captured = {}

        def fake_center(root, vm, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(add_chat=lambda _t: None)

        workspace = SimpleNamespace(roots=lambda: [], add_root=lambda f: f)
        with (
            patch("hud.control_center.ControlCenter", fake_center),
            patch("hud.viewmodel.HudViewModel", MagicMock()),
            patch("tools.system_tools.workspace", return_value=workspace),
        ):
            main._open_control_center(
                cast(Any, ui), SimpleNamespace(runtime=None), True
            )
        self.assertIs(captured["on_close"], ui._shutdown)

    def test_open_control_center_failure_in_single_window_shuts_down(self):
        import main

        ui = SimpleNamespace(root=object(), _shutdown=MagicMock())
        with patch("hud.viewmodel.HudViewModel", side_effect=RuntimeError("boom")):
            main._open_control_center(
                cast(Any, ui), SimpleNamespace(runtime=None), True
            )
        ui._shutdown.assert_called_once()


if __name__ == "__main__":
    unittest.main()
