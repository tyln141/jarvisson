"""Phase 5.1: installed video/photo application discovery and the Application Registry.

Everything runs against fake discovery sources: no registry, disk or process is touched.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.desktop.apps import (
    KNOWN_APPS, AppRegistry, DiscoverySources, InstalledApp, is_trusted_location)

PREMIERE = r"C:\Program Files\Adobe\Adobe Premiere Pro 2025\Adobe Premiere Pro.exe"
RESOLVE = r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"
GIMP = r"C:\Program Files\GIMP 2\bin\gimp-2.10.exe"
PHOTOSHOP = r"C:\Program Files\Adobe\Adobe Photoshop 2025\Photoshop.exe"


def sources(files=(), uninstall=(), app_paths=None, globs=None, versions=None, running=()):
    present = {p.lower() for p in files}
    return DiscoverySources(
        uninstall_entries=lambda: list(uninstall),
        app_paths=lambda: dict(app_paths or {}),
        glob_install=lambda patterns: [p for pat in patterns for p in (globs or {}).get(pat, [])],
        file_exists=lambda p: str(p).lower() in present,
        file_version=lambda p: (versions or {}).get(str(p)),
        find_exe=lambda location, names: next(
            (str(Path(location) / n) for n in names if str(Path(location) / n).lower() in present),
            None),
        running_names=lambda: set(running),
    )


class _Missing:
    key = name = None


class DiscoveryTests(unittest.TestCase):
    def test_nothing_installed_finds_nothing_and_says_so(self):
        registry = AppRegistry(sources())
        self.assertEqual(registry.scan(), [])
        self.assertIn("kurulu", registry.explain_missing("video").lower())
        self.assertIn("video", registry.explain_missing("video").lower())

    def test_app_paths_entry_is_found(self):
        reg = AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE}))
        found = {a.key: a for a in reg.scan()}
        self.assertIn("davinci_resolve", found)
        self.assertEqual(found["davinci_resolve"].exe_path, RESOLVE)
        self.assertEqual(found["davinci_resolve"].category, "video")
        self.assertEqual(found["davinci_resolve"].source, "app_paths")

    def test_uninstall_entry_with_install_location_is_found_with_version(self):
        entry = {"name": "GIMP 2.10.36", "version": "2.10.36",
                 "location": r"C:\Program Files\GIMP 2\bin", "icon": ""}
        reg = AppRegistry(sources(files=[GIMP], uninstall=[entry]))
        app = {a.key: a for a in reg.scan()}["gimp"]
        self.assertEqual(app.exe_path.lower(), GIMP.lower())
        self.assertEqual(app.version, "2.10.36")
        self.assertEqual(app.category, "photo")
        self.assertEqual(app.source, "uninstall")

    def test_install_glob_picks_the_newest_adobe_year(self):
        old = r"C:\Program Files\Adobe\Adobe Premiere Pro 2023\Adobe Premiere Pro.exe"
        reg = AppRegistry(sources(files=[old, PREMIERE], globs={
            r"Adobe\Adobe Premiere Pro *\Adobe Premiere Pro.exe": [old, PREMIERE]}))
        app = {a.key: a for a in reg.scan()}["premiere_pro"]
        self.assertEqual(app.exe_path, PREMIERE)

    def test_a_listed_but_missing_executable_is_not_reported_as_installed(self):
        entry = {"name": "GIMP 2.10", "version": "2.10", "location": r"C:\gone", "icon": ""}
        reg = AppRegistry(sources(uninstall=[entry]))
        self.assertEqual([a for a in reg.scan() if a.key == "gimp"], [])

    def test_unknown_programs_are_not_invented(self):
        entry = {"name": "Random Notes 3", "version": "1", "location": r"C:\x", "icon": ""}
        reg = AppRegistry(sources(files=[r"C:\x\notes.exe"], uninstall=[entry]))
        self.assertEqual(reg.scan(), [])

    def test_versions_come_from_the_file_when_the_registry_has_none(self):
        reg = AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE},
                                  versions={RESOLVE: "19.0.1"}))
        self.assertEqual({a.key: a for a in reg.scan()}["davinci_resolve"].version, "19.0.1")

    def test_unknown_version_is_none_not_zero(self):
        reg = AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE}))
        self.assertIsNone({a.key: a for a in reg.scan()}["davinci_resolve"].version)

    def test_running_state_is_reported(self):
        reg = AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE},
                                  running=["resolve.exe"]))
        self.assertTrue({a.key: a for a in reg.scan()}["davinci_resolve"].running)

    def test_a_broken_source_does_not_hide_the_others(self):
        src = sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE})

        def boom():
            raise OSError("registry unavailable")

        src.uninstall_entries = boom
        self.assertIn("davinci_resolve", {a.key for a in AppRegistry(src).scan()})


class TrustTests(unittest.TestCase):
    def test_untrusted_locations_are_rejected(self):
        for path in (r"C:\Users\x\AppData\Local\Temp\Resolve.exe",
                     r"C:\Users\x\Downloads\Photoshop.exe",
                     r"D:\jarvis\Resolve.exe"):
            self.assertFalse(is_trusted_location(path, project_dir=r"D:\jarvis"), path)

    def test_program_files_and_user_programs_are_trusted(self):
        for path in (RESOLVE, GIMP, r"C:\Users\x\AppData\Local\Programs\Kdenlive\kdenlive.exe",
                     r"C:\Program Files (x86)\Foo\foo.exe"):
            self.assertTrue(is_trusted_location(path, project_dir=r"D:\jarvis"), path)

    def test_non_exe_and_relative_paths_are_rejected(self):
        self.assertFalse(is_trusted_location(r"C:\Program Files\x\run.bat", project_dir=""))
        self.assertFalse(is_trusted_location("resolve.exe", project_dir=""))

    def test_registry_skips_an_app_found_only_in_a_temp_folder(self):
        bad = r"C:\Users\x\AppData\Local\Temp\Resolve.exe"
        reg = AppRegistry(sources(files=[bad], app_paths={"resolve.exe": bad}))
        self.assertEqual(reg.scan(), [])


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.reg = AppRegistry(sources(
            files=[PREMIERE, RESOLVE, GIMP, PHOTOSHOP],
            app_paths={"resolve.exe": RESOLVE, "gimp-2.10.exe": GIMP, "photoshop.exe": PHOTOSHOP,
                       "adobe premiere pro.exe": PREMIERE}))
        self.reg.scan()

    def _pick(self, *a, **k):
        app = self.reg.pick(*a, **k)
        return app if app is not None else _Missing()

    def _get(self, key):
        app = self.reg.get(key)
        return app if app is not None else _Missing()

    def test_categories(self):
        self.assertEqual({a.key for a in self.reg.apps("video")}, {"premiere_pro", "davinci_resolve"})
        self.assertEqual({a.key for a in self.reg.apps("photo")}, {"gimp", "photoshop"})

    def test_user_preference_wins(self):
        self.assertEqual(self._pick("video", prefer=["davinci_resolve"]).key, "davinci_resolve")
        self.assertEqual(self._pick("photo", prefer=["gimp"]).key, "gimp")

    def test_task_hints_choose_a_suitable_program(self):
        self.assertEqual(self._pick("video", task="renk düzeltme color grade").key,
                         "davinci_resolve")
        self.assertEqual(self._pick("photo", task="katman layers metin").key, "photoshop")

    def test_preference_for_a_missing_app_falls_back_to_an_installed_one(self):
        pick = self._pick("video", prefer=["kdenlive"])
        self.assertIn(pick.key, {"premiere_pro", "davinci_resolve"})

    def test_no_candidate_returns_none(self):
        empty = AppRegistry(sources())
        empty.scan()
        self.assertIsNone(empty.pick("video"))
        self.assertIsNone(self.reg.pick("audio"))

    def test_default_order_is_deterministic(self):
        first = self._pick("video").key
        self.assertEqual([self._pick("video").key for _ in range(5)], [first] * 5)

    def test_get_by_key(self):
        self.assertEqual(self._get("gimp").name, "GIMP")
        self.assertIsNone(self.reg.get("yok"))


class CatalogTests(unittest.TestCase):
    def test_catalog_has_unique_keys_and_valid_categories(self):
        keys = [spec.key for spec in KNOWN_APPS]
        self.assertEqual(len(keys), len(set(keys)))
        for spec in KNOWN_APPS:
            self.assertIn(spec.category, {"video", "photo"})
            self.assertTrue(spec.exe_names)
            self.assertTrue(all(n.lower().endswith(".exe") for n in spec.exe_names))

    def test_required_examples_are_in_the_catalog(self):
        keys = {s.key for s in KNOWN_APPS}
        self.assertLessEqual({"premiere_pro", "davinci_resolve", "photoshop", "gimp"}, keys)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "apps.json"

    def test_scan_writes_a_cache_with_paths_only(self):
        reg = AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE}),
                          cache_path=self.path)
        reg.scan()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["apps"][0]["key"], "davinci_resolve")
        self.assertEqual(set(data["apps"][0]), {"key", "name", "category", "exe_path", "version",
                                                "source"})

    def test_load_drops_entries_whose_files_vanished(self):
        AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE}),
                    cache_path=self.path).scan()
        fresh = AppRegistry(sources(files=[]), cache_path=self.path)
        self.assertEqual(fresh.load(), [])

    def test_load_returns_cached_apps_that_still_exist(self):
        AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE}),
                    cache_path=self.path).scan()
        fresh = AppRegistry(sources(files=[RESOLVE]), cache_path=self.path)
        self.assertEqual([a.key for a in fresh.load()], ["davinci_resolve"])

    def test_corrupt_cache_is_ignored(self):
        self.path.write_text("{bozuk", encoding="utf-8")
        self.assertEqual(AppRegistry(sources(), cache_path=self.path).load(), [])

    def test_cache_write_failure_never_breaks_a_scan(self):
        bad = Path(self.dir.name) / "dizin" / "apps.json"
        bad.parent.write_text("dosya", encoding="utf-8")  # parent is a file -> cannot write
        reg = AppRegistry(sources(files=[RESOLVE], app_paths={"resolve.exe": RESOLVE}),
                          cache_path=bad)
        self.assertEqual(len(reg.scan()), 1)

    def test_installed_app_describe_mentions_state(self):
        app = InstalledApp("gimp", "GIMP", "photo", GIMP, "2.10", "uninstall", True, True)
        text = app.describe()
        self.assertIn("GIMP", text)
        self.assertIn("2.10", text)
        self.assertIn("çalışıyor", text)


if __name__ == "__main__":
    unittest.main()
