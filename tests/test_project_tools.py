import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import project_tools
from actions.project_tools import (
    BASE_DIR,
    _discover_test_files,
    _is_safe_file,
    analyze_project,
    list_project_files,
)


class ProjectToolsTests(unittest.TestCase):
    def setUp(self):
        # Reports go to a temp dir, never into the real reports/ folder.
        # Must live inside the project tree: report paths are made project-relative.
        self.reports = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.reports.cleanup)
        patcher = patch.object(project_tools, "REPORT_DIR", Path(self.reports.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def latest_report(self) -> str:
        reports = sorted(Path(self.reports.name).glob("project-analysis-*.md"))
        self.assertTrue(reports)
        return reports[-1].read_text(encoding="utf-8")

    def test_secret_files_are_excluded(self):
        self.assertFalse(_is_safe_file(BASE_DIR / "config" / "api_keys.json"))
        self.assertFalse(_is_safe_file(BASE_DIR / ".env"))

    def test_virtualenv_folders_are_skipped_whatever_their_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "env" / "Lib").mkdir(parents=True)
            (root / "env" / "pyvenv.cfg").write_text("home = x\n", encoding="utf-8")
            (root / "env" / "Lib" / "dep.py").write_text("x = 1\n", encoding="utf-8")
            (root / "app.py").write_text("y = 2\n", encoding="utf-8")
            with patch.object(project_tools, "BASE_DIR", root):
                seen = {p.relative_to(root).as_posix() for p in project_tools._candidate_paths()}
                self.assertEqual(seen, {"app.py"})
                self.assertFalse(_is_safe_file(root / "env" / "Lib" / "dep.py"))
                self.assertTrue(_is_safe_file(root / "app.py"))

    def test_source_files_are_listed(self):
        listing = list_project_files()
        self.assertIn("main.py", listing)
        self.assertNotIn("api_keys.json", listing)

    def test_analysis_creates_nontrivial_report(self):
        result = analyze_project("test incelemesi")
        self.assertIn("project-analysis-", result)
        content = self.latest_report()
        self.assertIn("## Dosya envanteri", content)
        self.assertIn("## Python kaynak analizi", content)
        self.assertIn("Testler otomatik olarak çalıştırılmadı", content)
        self.assertGreater(len(content), 500)

    def test_analysis_contains_file_and_line_findings(self):
        analyze_project("satır bulgusu testi")
        content = self.latest_report()
        self.assertIn("## Python kaynak analizi", content)
        self.assertRegex(content, r"`[^`]+:\d+:\d+` `PY-")

    def test_test_discovery_is_scoped_to_safe_test_files(self):
        discovered = _discover_test_files()
        self.assertIn("tests/test_project_tools.py", discovered)
        self.assertNotIn("config/api_keys.json", discovered)

    def test_real_reports_directory_is_untouched(self):
        before = set((BASE_DIR / "reports").glob("*.md")) if (BASE_DIR / "reports").exists() else set()
        analyze_project("izolasyon")
        after = set((BASE_DIR / "reports").glob("*.md")) if (BASE_DIR / "reports").exists() else set()
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
