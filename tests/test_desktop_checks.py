"""Phase 5.2 follow-up: declarative expect/verify checks wired into the desktop tools."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.desktop import checks
from tests.test_app_registry import PREMIERE
from tests.test_desktop_control import FakeBackend, win
from tests.test_desktop_tools import registry
from tools import desktop_tools


class TitleCheckTests(unittest.TestCase):
    def test_matches_foreground_title_case_insensitively(self):
        check = checks.title_check(lambda: [win(title="Dışa Aktarma Ayarları")], "dışa aktarma", sleep=lambda s: None)
        self.assertTrue(check())

    def test_ignores_background_windows(self):
        windows = [win(title="Proje", fg=True), win(hwnd=11, title="Dışa Aktar", fg=False)]
        self.assertFalse(checks.title_check(lambda: windows, "Dışa Aktar", sleep=lambda s: None)())

    def test_polls_until_the_window_appears(self):
        seen = iter([[win(title="Proje")], [win(title="Proje")], [win(title="Export")]])
        slept = []
        check = checks.title_check(lambda: next(seen), "export", polls=5, delay=0.3, sleep=slept.append)
        self.assertTrue(check())
        self.assertEqual(slept, [0.3, 0.3])

    def test_gives_up_after_the_poll_limit(self):
        slept = []
        check = checks.title_check(lambda: [win(title="Proje")], "export", polls=3, delay=0.1, sleep=slept.append)
        self.assertFalse(check())
        self.assertEqual(len(slept), 2)

    def test_no_foreground_window_is_a_mismatch(self):
        self.assertFalse(checks.title_check(lambda: [], "x", sleep=lambda s: None)())


class FileCheckTests(unittest.TestCase):
    def test_new_file_after_the_check_was_built_passes(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            target = Path(tmp) / "cikti.mp4"
            check = checks.file_check(str(target), sleep=lambda s: None)
            self.assertFalse(check())
            target.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
            self.assertTrue(check())

    def test_preexisting_old_file_does_not_count(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            target = Path(tmp) / "eski.mp4"
            target.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
            import os
            import time
            os.utime(target, (time.time() - 3600, time.time() - 3600))
            self.assertFalse(checks.file_check(str(target), sleep=lambda s: None)())


class ToolWiringTests(unittest.TestCase):
    def setUp(self):
        self.reg = registry([PREMIERE], {"adobe premiere pro.exe": PREMIERE})
        self.reg.scan()
        self.backend = FakeBackend()
        self.windows = [win(title="Premiere Pro - Proje")]
        self.focused = []
        for p in (patch.object(desktop_tools, "_registry", lambda: self.reg),
                  patch.object(desktop_tools, "PyAutoGuiBackend", lambda: self.backend),
                  patch("engines.system.windows.list_windows", lambda *a, **k: list(self.windows)),
                  patch("engines.system.windows.focus_window", lambda h: self.focused.append(h) or True),
                  patch.object(desktop_tools, "_sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def act(self, actions, **kw):
        return desktop_tools.desktop_act({"app": "premiere_pro", "dry_run": False, "actions": actions, **kw})

    def test_real_run_requires_an_expected_title_on_the_first_action(self):
        text = self.act([{"kind": "click", "x": 1, "y": 1}])
        self.assertTrue(text.startswith("Hata"), text)
        self.assertIn("expect_title", text)
        self.assertEqual(self.backend.calls, [])

    def test_expected_title_present_lets_the_action_run(self):
        text = self.act([{"kind": "click", "x": 1, "y": 1, "expect_title": "Premiere Pro"}])
        self.assertIn("Tamamlandı", text)
        self.assertEqual(self.backend.calls, [("click", 1, 1)])

    def test_expected_title_mismatch_stops_without_input(self):
        text = self.act([{"kind": "type", "text": "x", "expect_title": "Dışa Aktar", "label": "export"}])
        self.assertIn("Durduruldu", text)
        self.assertEqual(self.backend.calls, [])

    def test_post_action_title_verification_failure_stops_the_sequence(self):
        text = self.act([
            {"kind": "hotkey", "keys": ["ctrl", "m"], "expect_title": "Premiere", "verify_title": "Export Settings"},
            {"kind": "click", "x": 5, "y": 5}])
        self.assertIn("Durduruldu", text)
        self.assertEqual(self.backend.calls, [("hotkey", ("ctrl", "m"))])

    def test_dry_run_does_not_need_checks(self):
        text = desktop_tools.desktop_act({"app": "premiere_pro", "actions": [{"kind": "click", "x": 1, "y": 1}]})
        self.assertIn("dry-run", text)


if __name__ == "__main__":
    unittest.main()
