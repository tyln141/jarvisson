"""Creator tools must not overwrite files or the source, and must verify what they export."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import creator_tools as T

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


class CreatorSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.src = self.dir / "kaynak.mp4"
        self.src.write_bytes(MP4)
        self.runs = []
        for p in (patch.object(T, "_in_ws", lambda path, must_exist=True: str(path)),
                  patch.object(T.media, "find_ffmpeg", lambda: "ffmpeg"),
                  patch.object(T.media, "run", self.fake_run)):
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, cmd, timeout=0):
        self.runs.append(cmd)
        Path(cmd[-1]).write_bytes(MP4)
        return SimpleNamespace(returncode=0, stderr="")

    def args(self, out):
        return {"src": str(self.src), "out": str(out), "start": 0, "end": 1}

    def test_cut_creates_and_verifies_a_new_file(self):
        text = T.video_cut(self.args(self.dir / "kes.mp4"))
        self.assertIn("Kesildi", text)
        self.assertIn("doğrulandı", text)

    def test_cut_refuses_to_overwrite_an_existing_file(self):
        existing = self.dir / "var.mp4"
        existing.write_bytes(b"degerli")
        text = T.video_cut(self.args(existing))
        self.assertTrue(text.startswith("Hata"), text)
        self.assertEqual(existing.read_bytes(), b"degerli")
        self.assertEqual(self.runs, [])

    def test_cut_never_targets_the_source(self):
        self.assertTrue(T.video_cut(self.args(self.src)).startswith("Hata"))
        self.assertEqual(self.runs, [])
        self.assertEqual(self.src.read_bytes(), MP4)

    def test_vertical_refuses_overwrite(self):
        existing = self.dir / "v.mp4"
        existing.write_bytes(b"x")
        self.assertTrue(T.video_to_vertical({"src": str(self.src), "out": str(existing)}).startswith("Hata"))
        self.assertEqual(self.runs, [])

    def test_bad_export_is_reported_as_unverified(self):
        def empty_run(cmd, timeout=0):
            Path(cmd[-1]).write_bytes(b"")
            return SimpleNamespace(returncode=0, stderr="")

        with patch.object(T.media, "run", empty_run):
            text = T.video_cut(self.args(self.dir / "bos.mp4"))
        self.assertIn("doğrulanamadı", text)

    def test_thumbnail_refuses_overwrite(self):
        existing = self.dir / "kapak.png"
        existing.write_bytes(b"x")
        self.assertTrue(T.make_thumbnail({"title": "A", "out": str(existing)}).startswith("Hata"))
        self.assertEqual(existing.read_bytes(), b"x")


if __name__ == "__main__":
    unittest.main()
