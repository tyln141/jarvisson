import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import open_app as module


class OpenAppSecurityTests(unittest.TestCase):
    def setUp(self):
        patcher_start = patch.object(module.os, "startfile", create=True)
        patcher_popen = patch.object(module.subprocess, "Popen")
        self.startfile = patcher_start.start()
        self.popen = patcher_popen.start()
        self.addCleanup(patcher_start.stop)
        self.addCleanup(patcher_popen.stop)

    def assert_nothing_launched(self):
        self.startfile.assert_not_called()
        self.popen.assert_not_called()

    def test_paths_urls_and_protocols_are_rejected(self):
        for value in (
            r"C:\Windows\System32\calc.exe",
            r"\\server\share\evil.exe",
            "https://example.com",
            "file:///C:/x.bat",
            "javascript:alert(1)",
            "ms-msdt:/id PCWDiagnostic",
            "..\\evil",
            "calc.exe /c something",
            "-flag",
            "a" * 80,
        ):
            with self.subTest(value=value):
                result = module.open_app(value)
                self.assertTrue(
                    "Güvenlik" in result or "bulunamadı" in result, result
                )
                self.assert_nothing_launched()

    def test_known_alias_still_launches_from_path(self):
        with patch.object(module.shutil, "which", return_value=r"C:\Windows\System32\calc.exe"):
            result = module.open_app("Hesap Makinesi")
        self.assertIn("açıldı", result)
        self.popen.assert_called_once()

    def test_known_alias_keeps_uri_and_association_fallback(self):
        self.assertIn("açıldı", module.open_app("ayarlar"))
        self.startfile.assert_called_with("ms-settings:")
        self.startfile.reset_mock()
        with patch.object(module.shutil, "which", return_value=None):
            self.assertIn("açıldı", module.open_app("spotify"))
        self.startfile.assert_called_with("Spotify")

    def test_unlisted_name_opens_only_an_installed_start_menu_shortcut(self):
        with tempfile.TemporaryDirectory() as directory:
            programs = Path(directory)
            (programs / "Obsidian.lnk").write_bytes(b"")
            (programs / "Uninstall Obsidian.lnk").write_bytes(b"")
            with patch.object(module, "_start_menu_dirs", return_value=[programs]), \
                    patch.object(module.shutil, "which", return_value=None):
                self.assertIn("açıldı", module.open_app("obsidian"))
                self.assertEqual(Path(self.startfile.call_args.args[0]).name, "Obsidian.lnk")
                self.startfile.reset_mock()
                self.assertIn("bulunamadı", module.open_app("Unknown App"))
                self.assert_nothing_launched()

    def test_executable_found_in_project_or_cwd_is_not_launched(self):
        planted = str(module.PROJECT_DIR / "evil.exe")
        with patch.object(module.shutil, "which", return_value=planted), \
                patch.object(module, "_start_menu_dirs", return_value=[]):
            result = module.open_app("evil")
        self.assertIn("bulunamadı", result)
        self.assert_nothing_launched()

    def test_empty_name(self):
        self.assertIn("belirtilmedi", module.open_app("  "))


if __name__ == "__main__":
    unittest.main()
