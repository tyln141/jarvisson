"""Phase 5.2: safe desktop control over fake backend / fake windows (no real input)."""

import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.desktop.apps import AppRegistry
from engines.desktop.control import Action, DesktopController
from engines.system.windows import WindowInfo
from tests.test_app_registry import PREMIERE, sources


def win(hwnd=10, process="Adobe Premiere Pro.exe", title="Proje", monitor=1, fg=True, minimized=False):
    return WindowInfo(hwnd, title, 100 + hwnd, process, 0, 0, 800, 600, monitor, minimized, fg)


class FakeBackend:
    def __init__(self):
        self.calls = []

    def click(self, x, y):
        self.calls.append(("click", x, y))

    def type_text(self, text):
        self.calls.append(("type", text))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))


class Env:
    def __init__(self, windows=None, launch_ok=True):
        self.backend = FakeBackend()
        self.windows = windows if windows is not None else [win()]
        self.launched = []
        self.focused = []
        self.launch_ok = launch_ok
        self.cancel = threading.Event()
        reg = AppRegistry(sources(files=[PREMIERE], app_paths={"adobe premiere pro.exe": PREMIERE}))
        reg.scan()
        self.registry = reg

    def controller(self, dry_run=False, **kw):
        return DesktopController(
            self.registry, self.backend, list_windows=lambda: list(self.windows),
            launch=lambda p: (self.launched.append(p), self.launch_ok)[1],
            focus=lambda h: (self.focused.append(h), True)[1],
            cancel=self.cancel, dry_run=dry_run, sleep=lambda s: None, **kw)


class LaunchTests(unittest.TestCase):
    def test_dry_run_is_the_default_and_touches_nothing(self):
        env = Env()
        ctl = DesktopController(env.registry, env.backend, list_windows=lambda: env.windows,
                                launch=lambda p: env.launched.append(p) or True)
        res = ctl.launch("premiere_pro")
        self.assertEqual(res.status, "dry_run")
        self.assertEqual(env.launched, [])

    def test_launch_only_registered_keys(self):
        env = Env()
        res = env.controller().launch("C:\\Windows\\System32\\cmd.exe")
        self.assertEqual(res.status, "stopped")
        self.assertEqual(env.launched, [])

    def test_launch_uses_the_registry_path(self):
        env = Env()
        res = env.controller().launch("premiere_pro")
        self.assertEqual(res.status, "completed")
        self.assertEqual(env.launched, [PREMIERE])

    def test_launch_failure_is_reported(self):
        env = Env(launch_ok=False)
        self.assertEqual(env.controller().launch("premiere_pro").status, "stopped")

    def test_missing_app_is_reported(self):
        env = Env()
        res = env.controller().launch("gimp")
        self.assertEqual(res.status, "stopped")
        self.assertIn("kurulu değil", res.reason)


class ActionTests(unittest.TestCase):
    def test_actions_run_in_order_on_the_right_window(self):
        env = Env()
        res = env.controller().run("premiere_pro", [Action("click", x=5, y=6), Action("type", text="merhaba"),
                                                     Action("hotkey", keys=("ctrl", "s"))])
        self.assertEqual(res.status, "completed")
        self.assertEqual(env.backend.calls, [("click", 5, 6), ("type", "merhaba"), ("hotkey", ("ctrl", "s"))])

    def test_dry_run_sends_no_input(self):
        env = Env()
        res = env.controller(dry_run=True).run("premiere_pro", [Action("click", x=1, y=1)])
        self.assertEqual(res.status, "dry_run")
        self.assertEqual(env.backend.calls, [])
        self.assertEqual(len(res.journal), 1)

    def test_wrong_foreground_window_stops_before_any_input(self):
        env = Env([win(process="chrome.exe", title="Banka"), win(hwnd=11, fg=False)])
        res = env.controller().run("premiere_pro", [Action("type", text="sifre")])
        self.assertEqual(res.status, "stopped")
        self.assertEqual(env.backend.calls, [])

    def test_background_target_is_focused_then_verified(self):
        env = Env([win(fg=False)])
        # focus succeeds but the fake never flips foreground -> must stop, not type blindly
        res = env.controller().run("premiere_pro", [Action("type", text="x")])
        self.assertEqual(env.focused, [10])
        self.assertEqual(res.status, "stopped")
        self.assertEqual(env.backend.calls, [])

    def test_wrong_monitor_stops(self):
        env = Env([win(monitor=2)])
        res = env.controller().run("premiere_pro", [Action("click", x=1, y=1)], monitor=1)
        self.assertEqual(res.status, "stopped")
        self.assertIn("monitör", res.reason)
        self.assertEqual(env.backend.calls, [])

    def test_minimized_window_stops(self):
        env = Env([win(minimized=True, fg=False)])
        self.assertEqual(env.controller().run("premiere_pro", [Action("click", x=1, y=1)]).status, "stopped")

    def test_unexpected_ui_state_stops_and_skips_the_rest(self):
        env = Env()
        res = env.controller().run("premiere_pro", [
            Action("click", x=1, y=1, expect=lambda: False, label="Dışa aktar penceresi"),
            Action("type", text="asla")])
        self.assertEqual(res.status, "stopped")
        self.assertEqual(res.done, 0)
        self.assertEqual(env.backend.calls, [])
        self.assertIn("Dışa aktar penceresi", res.reason)

    def test_postcondition_failure_stops(self):
        env = Env()
        res = env.controller().run("premiere_pro", [
            Action("click", x=1, y=1, verify=lambda: False, label="menü"), Action("click", x=2, y=2)])
        self.assertEqual(res.status, "stopped")
        self.assertEqual(len(env.backend.calls), 1)

    def test_window_changing_midway_stops(self):
        env = Env()
        ctl = env.controller()

        def swap():
            env.windows = [win(process="chrome.exe")]
            return True

        res = ctl.run("premiere_pro", [Action("click", x=1, y=1, verify=swap), Action("type", text="gizli")])
        self.assertEqual(res.status, "stopped")
        self.assertNotIn(("type", "gizli"), env.backend.calls)

    def test_cancel_between_actions(self):
        env = Env()
        res = env.controller().run("premiere_pro", [
            Action("click", x=1, y=1, verify=lambda: env.cancel.set() or True), Action("click", x=2, y=2)])
        self.assertEqual(res.status, "cancelled")
        self.assertEqual(res.done, 1)
        self.assertEqual(len(env.backend.calls), 1)

    def test_already_cancelled_runs_nothing(self):
        env = Env()
        env.cancel.set()
        self.assertEqual(env.controller().run("premiere_pro", [Action("click", x=1, y=1)]).status, "cancelled")

    def test_unknown_action_and_blocked_hotkeys_are_rejected(self):
        env = Env()
        for bad in (Action("drag"), Action("hotkey", keys=("alt", "f4")), Action("hotkey", keys=("win", "r")),
                    Action("hotkey", keys=("ctrl", "alt", "delete"))):
            self.assertEqual(env.controller().run("premiere_pro", [bad]).status, "stopped", bad)
        self.assertEqual(env.backend.calls, [])

    def test_action_limit(self):
        env = Env()
        res = env.controller(max_actions=2).run("premiere_pro", [Action("click", x=1, y=1)] * 3)
        self.assertEqual(res.status, "stopped")
        self.assertEqual(env.backend.calls, [])

    def test_backend_error_stops(self):
        env = Env()

        def boom(x, y):
            raise OSError("x")

        env.backend.click = boom
        res = env.controller().run("premiere_pro", [Action("click", x=1, y=1)])
        self.assertEqual(res.status, "stopped")


class JournalTests(unittest.TestCase):
    def test_typed_text_is_never_journaled(self):
        env = Env()
        res = env.controller().run("premiere_pro", [Action("type", text="çok-gizli-parola")])
        dump = repr(res.journal)
        self.assertNotIn("çok-gizli-parola", dump)
        self.assertIn("16", dump)

    def test_journal_records_each_step_status(self):
        env = Env()
        res = env.controller().run("premiere_pro", [Action("click", x=1, y=1)])
        self.assertEqual([e["status"] for e in res.journal], ["ok"])
        self.assertEqual(res.journal[0]["kind"], "click")


if __name__ == "__main__":
    unittest.main()
