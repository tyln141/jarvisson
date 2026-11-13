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


if __name__ == "__main__":
    unittest.main()
