import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.system import files as F, monitors, telemetry, windows


@unittest.skipUnless(os.name == "nt", "Windows only")
class MonitorTests(unittest.TestCase):
    def test_real_monitors(self):
        mons = monitors.list_monitors()
        self.assertGreaterEqual(len(mons), 1)
        self.assertEqual([m.index for m in mons], list(range(1, len(mons) + 1)))
        self.assertEqual(sum(1 for m in mons if m.primary), 1)
        for m in mons:
            self.assertGreater(m.width, 0)
            self.assertGreater(m.scale, 0)

    def test_monitor_for_rect_pure(self):
        a = monitors.Monitor(1, "a", True, 0, 0, 1920, 1080, 0, 0, 1920, 1040, 1.0)
        b = monitors.Monitor(2, "b", False, 1920, 0, 1920, 1080, 1920, 0, 1920, 1080, 1.0)
        self.assertEqual(monitors.monitor_for_rect(100, 100, 500, 500, [a, b]).index, 1)
        self.assertEqual(monitors.monitor_for_rect(1800, 0, 2600, 400, [a, b]).index, 2)  # more area on b
        self.assertIsNone(monitors.monitor_for_rect(9000, 9000, 9100, 9100, [a, b]))

    def test_real_windows_listing(self):
        rows = windows.list_windows()
        self.assertTrue(all(w.monitor >= 0 for w in rows))
        self.assertEqual(windows.find_windows(""), [])

    def test_move_window_invalid_monitor(self):
        self.assertIn("yok", windows.move_window_to_monitor(1, 99))


@unittest.skipUnless(os.name == "nt", "Windows only")
class TkWindowMoveTest(unittest.TestCase):
    def test_move_own_tk_window_to_each_monitor(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as exc:  # no display
            self.skipTest(f"Tk unavailable: {exc}")
        try:
            root.title("jarvis-move-test-window")
            root.geometry("300x200+50+50")
            root.update()
            hwnd = int(root.winfo_id())
            top = windows.user32.GetParent(hwnd) or hwnd
            for mon in monitors.list_monitors():
                result = windows.move_window_to_monitor(top, mon.index)
                root.update()
                self.assertIn("taşındı", result)
                info = [w for w in windows.list_windows() if w.hwnd == top]
                self.assertTrue(info, "window not listed")
                self.assertEqual(info[0].monitor, mon.index)
        finally:
            root.destroy()


class TelemetryTests(unittest.TestCase):
    def test_snapshot_shape(self):
        s = telemetry.snapshot(net_sample_s=0.1, with_gpu=False)
        self.assertGreaterEqual(s.cpu, 0)
        self.assertGreater(s.ram_total_gb, 0)
        text = telemetry.format_status(s)
        self.assertIn("RAM", text)
        self.assertIn("GPU kullanımı okunamadı", text)  # honest when not queried


class FileSandboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        base = Path(self.tmp.name).resolve()
        self.root, self.outside = base / "ws", base / "outside"
        self.root.mkdir()
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("sir")
        (self.root / "a.txt").write_text("merhaba")
        (self.root / ".env").write_text("KEY=1")
        self.store = [str(self.root)]
        self.ws = F.Workspace(lambda: list(self.store), lambda r: self.store.__setitem__(slice(None), r),
                              base / "journal.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_inside_and_blocks_outside(self):
        self.assertEqual(self.ws.read_text("a.txt"), "merhaba")
        for bad in (str(self.outside / "secret.txt"), "..\\outside\\secret.txt", "../outside/secret.txt"):
            with self.assertRaises(F.FileGuardError, msg=bad):
                self.ws.read_text(bad)

    def test_prefix_sibling_not_inside(self):
        sibling = self.root.parent / "ws-evil"
        sibling.mkdir()
        (sibling / "x.txt").write_text("x")
        with self.assertRaises(F.FileGuardError):
            self.ws.read_text(str(sibling / "x.txt"))

    def test_credentials_blocked_and_hidden(self):
        with self.assertRaises(F.FileGuardError):
            self.ws.read_text(".env")
        self.assertFalse(any(".env" in row for row in self.ws.list_dir(".")))
        self.assertFalse(any(".env" in h for h in self.ws.search(".env")))

    def test_symlink_escape_blocked(self):
        link = self.root / "link"
        try:
            os.symlink(self.outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlink privilege unavailable")
        with self.assertRaises(F.FileGuardError):
            self.ws.read_text("link/secret.txt")

    def test_no_roots_fails_closed(self):
        self.store.clear()
        with self.assertRaises(F.FileGuardError):
            self.ws.list_dir(".")

    def test_add_root_rejects_drive_and_system(self):
        for bad in ("C:\\", "C:\\Windows", os.path.expandvars("%APPDATA%")):
            with self.assertRaises(F.FileGuardError, msg=bad):
                self.ws.add_root(bad)

    def test_copy_move_undo(self):
        self.ws.copy("a.txt", "b.txt")
        self.assertTrue((self.root / "b.txt").exists())
        with self.assertRaises(F.FileGuardError):
            self.ws.copy("a.txt", "b.txt")  # no overwrite
        self.ws.move("b.txt", "c.txt")
        self.assertTrue((self.root / "c.txt").exists())
        self.ws.undo_last()  # undo move
        self.assertTrue((self.root / "b.txt").exists() and not (self.root / "c.txt").exists())
        self.ws.undo_last()  # undo copy -> recycle bin
        self.assertFalse((self.root / "b.txt").exists())
        self.assertTrue((self.root / "a.txt").exists())

    def test_move_onto_existing_refused(self):
        (self.root / "z.txt").write_text("z")
        with self.assertRaises(F.FileGuardError):
            self.ws.move("a.txt", "z.txt")
        self.assertEqual((self.root / "z.txt").read_text(), "z")

    def test_mkdir_and_undo(self):
        self.ws.mkdir("sub/deep")
        self.assertTrue((self.root / "sub" / "deep").is_dir())
        self.ws.undo_last()
        self.assertFalse((self.root / "sub" / "deep").exists())

    @unittest.skipUnless(os.name == "nt", "Recycle Bin is Windows only")
    def test_trash_uses_recycle_bin_and_protects_root(self):
        (self.root / "gone.txt").write_text("bye")
        self.ws.trash("gone.txt")
        self.assertFalse((self.root / "gone.txt").exists())
        with self.assertRaises(F.FileGuardError):
            self.ws.trash(str(self.root))
        self.assertTrue(self.root.exists())

    def test_binary_refused(self):
        (self.root / "b.bin").write_bytes(b"\x00\x01\x02")
        with self.assertRaises(F.FileGuardError):
            self.ws.read_text("b.bin")


class ToolRegistrationTests(unittest.TestCase):
    def test_risks_and_taint(self):
        from tools import system_tools as T
        spec = {t.name: t for t in T.TOOLS}
        for name in ("file_trash", "close_window"):
            self.assertEqual(spec[name].risk, "high")
        # workspace_add: write (P0-2); broad folders still confirm via policy, see test_p0_workspace.
        self.assertEqual(spec["workspace_add"].risk, "write")
        self.assertTrue(spec["file_read"].taints)
        self.assertEqual(spec["list_monitors"].risk, "read")

    def test_tool_outside_workspace_returns_error_not_exception(self):
        from tools import system_tools as T
        from unittest.mock import patch
        ws = F.Workspace(lambda: [], lambda r: None)
        with patch.object(T, "_default_workspace", lambda: ws):
            self.assertTrue(T.file_read({"path": "C:\\Windows\\win.ini"}).startswith("Hata"))


if __name__ == "__main__":
    unittest.main()
