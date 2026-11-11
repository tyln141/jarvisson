"""BASLAT_JARVIS.bat sözleşmesi (S1-03): venv proje dışında, tzdata kontrolü, yalnızca-kontrol kipi."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BAT = ROOT / "BASLAT_JARVIS.bat"


def _run_check(local_appdata: str):
    env = dict(os.environ)
    env["LOCALAPPDATA"] = local_appdata
    env["JARVIS_LAUNCH_CHECK"] = "1"
    return subprocess.run(
        ["cmd", "/c", str(BAT)], cwd=str(ROOT), env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, stdin=subprocess.DEVNULL,
    )


@unittest.skipUnless(os.name == "nt", "Windows başlatıcısı")
class LauncherTests(unittest.TestCase):
    def test_static_contract(self):
        text = BAT.read_text(encoding="utf-8")
        self.assertIn(r"%LOCALAPPDATA%\JARVIS\venv314", text)
        self.assertIn("tzdata", text)
        self.assertIn("JARVIS_LAUNCH_CHECK", text)
        self.assertNotIn(r"%~dp0venv", text)
        self.assertNotIn("-m venv venv", text)

    def test_check_mode_missing_venv_fails_without_creating_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _run_check(tmp)
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse((Path(tmp) / "JARVIS").exists(), "kontrol kipi venv oluşturmamalı")
        self.assertFalse((ROOT / "venv").exists(), "proje içine venv oluşturulmamalı")

    def test_check_mode_with_real_venv_exits_zero_without_launching(self):
        py = Path(os.environ.get("LOCALAPPDATA", "")) / "JARVIS" / "venv314" / "Scripts" / "python.exe"
        if not py.exists():
            self.skipTest("venv314 bu makinede yok (ortama bağlı)")
        r = _run_check(os.environ["LOCALAPPDATA"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("KONTROL TAMAM", r.stdout)
        self.assertNotIn("baslatiliyor", r.stdout)


if __name__ == "__main__":
    unittest.main()
