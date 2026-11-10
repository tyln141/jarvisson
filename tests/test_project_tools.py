import unittest
from pathlib import Path
from actions.project_tools import (
    BASE_DIR,
    _discover_test_files,
    _is_safe_file,
    analyze_project,
    list_project_files,
)


class ProjectToolsTests(unittest.TestCase):
    def test_secret_files_are_excluded(self):
        self.assertFalse(_is_safe_file(BASE_DIR / "config" / "api_keys.json"))
        self.assertFalse(_is_safe_file(BASE_DIR / ".env"))

    def test_source_files_are_listed(self):
        listing = list_project_files()
        self.assertIn("main.py", listing)
        self.assertNotIn("api_keys.json", listing)

    def test_analysis_creates_nontrivial_report(self):
        result = analyze_project("test incelemesi")
        self.assertIn("project-analysis-", result)
        reports = list((BASE_DIR / "reports").glob("project-analysis-*.md"))
        self.assertTrue(reports)
        content = reports[-1].read_text(encoding="utf-8")
        self.assertIn("## Dosya envanteri", content)
        self.assertIn("## Python kaynak analizi", content)
        self.assertIn("Testler otomatik olarak çalıştırılmadı", content)
        self.assertGreater(len(content), 500)

    def test_analysis_contains_file_and_line_findings(self):
        analyze_project("satır bulgusu testi")
        reports = sorted((BASE_DIR / "reports").glob("project-analysis-*.md"))
        content = reports[-1].read_text(encoding="utf-8")
        self.assertIn("## Python kaynak analizi", content)
        self.assertRegex(content, r"`[^`]+:\d+:\d+` `PY-")

    def test_test_discovery_is_scoped_to_safe_test_files(self):
        discovered = _discover_test_files()
        self.assertIn("tests/test_project_tools.py", discovered)
        self.assertNotIn("config/api_keys.json", discovered)


if __name__ == "__main__":
    unittest.main()
