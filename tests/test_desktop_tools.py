"""Phase 5.1 tools: list_editing_apps / pick_editing_app over a fake registry."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.desktop.apps import AppRegistry
from tests.test_app_registry import GIMP, PREMIERE, RESOLVE, sources
from tools import desktop_tools


def registry(files=(), app_paths=None):
    reg = AppRegistry(sources(files=list(files), app_paths=app_paths or {}))
    return reg


class ToolTests(unittest.TestCase):
    def use(self, reg):
        return patch.object(desktop_tools, "_registry", lambda: reg)

    def test_listing_shows_installed_programs_with_versions(self):
        reg = registry([RESOLVE, GIMP], {"resolve.exe": RESOLVE, "gimp-2.10.exe": GIMP})
        with self.use(reg):
            text = desktop_tools.list_editing_apps({"refresh": True})
        self.assertIn("DaVinci Resolve", text)
        self.assertIn("GIMP", text)
        self.assertIn("video düzenleme", text)

    def test_listing_with_nothing_installed_says_so_and_names_the_search(self):
        with self.use(registry()):
            text = desktop_tools.list_editing_apps({"refresh": True})
        self.assertIn("bulunamadı", text)
        self.assertIn("Premiere", text)

    def test_pick_recommends_one_and_lists_alternatives(self):
        reg = registry([RESOLVE, PREMIERE], {"resolve.exe": RESOLVE, "adobe premiere pro.exe": PREMIERE})
        with self.use(reg):
            text = desktop_tools.pick_editing_app({"category": "video", "task": "renk color grade"})
        self.assertIn("Önerilen: DaVinci Resolve", text)
        self.assertIn("Alternatif", text)
        self.assertIn("Premiere", text)

    def test_pick_reports_missing_category_honestly(self):
        with self.use(registry([RESOLVE], {"resolve.exe": RESOLVE})):
            text = desktop_tools.pick_editing_app({"category": "photo"})
        self.assertIn("Kurulu fotoğraf düzenleme programı bulunamadı", text)

    def test_pick_rejects_unknown_categories(self):
        with self.use(registry()):
            self.assertTrue(desktop_tools.pick_editing_app({"category": "audio"}).startswith("Hata"))

    def test_scan_failure_is_reported_not_raised(self):
        class Broken:
            def scan(self):
                raise RuntimeError("x")

            def load(self):
                return []

            def apps(self, category=None):
                return []

            def explain_missing(self, category):
                return "yok"

        with self.use(Broken()):
            self.assertTrue(desktop_tools.list_editing_apps({"refresh": True}).startswith("Hata"))

    def test_tools_are_read_only_and_registered(self):
        from core.dynamic_tools import discover
        tools = {t.name: t for t in discover("tools").tools}
        for name in ("list_editing_apps", "pick_editing_app"):
            self.assertEqual(tools[name].risk, "read", name)


class ControlToolTests(unittest.TestCase):
    def test_control_tools_are_high_risk_except_stop(self):
        from core.dynamic_tools import discover
        tools = {t.name: t for t in discover("tools").tools}
        self.assertEqual(tools["desktop_launch_app"].risk, "high")
        self.assertEqual(tools["desktop_act"].risk, "high")
        self.assertEqual(tools["desktop_stop"].risk, "read")

    def test_default_is_dry_run_and_sends_no_input(self):
        reg = registry([PREMIERE], {"adobe premiere pro.exe": PREMIERE})
        reg.scan()
        with patch.object(desktop_tools, "_registry", lambda: reg), \
                patch.object(desktop_tools, "PyAutoGuiBackend", side_effect=AssertionError("real input")), \
                patch.object(desktop_tools, "real_launch", side_effect=AssertionError("real launch")), \
                patch("engines.system.windows.list_windows", return_value=[]):
            launch = desktop_tools.desktop_launch_app({"app": "premiere_pro"})
            act = desktop_tools.desktop_act({"app": "premiere_pro",
                                             "actions": [{"kind": "click", "x": 1, "y": 2}]})
        self.assertIn("dry-run", launch)
        self.assertIn("dry-run", act)

    def test_bad_actions_are_reported(self):
        self.assertTrue(desktop_tools.desktop_act({"app": "x", "actions": []}).startswith("Hata"))
        self.assertTrue(desktop_tools.desktop_act({"app": "x", "actions": [{"kind": "click", "x": "a"}]})
                        .startswith("Hata"))

    def test_stop_sets_the_cancel_flag(self):
        desktop_tools._CANCEL.clear()
        desktop_tools.desktop_stop({})
        self.assertTrue(desktop_tools._CANCEL.is_set())
        desktop_tools._CANCEL.clear()


if __name__ == "__main__":
    unittest.main()
