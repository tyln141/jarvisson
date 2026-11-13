"""Phase 5.6 file safety: originals protected, copies verified, no silent overwrite, exports checked."""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.desktop import fileguard as fg

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, name, data=b"orijinal"):
        p = self.dir / name
        p.write_bytes(data)
        return p


class SnapshotTests(Base):
    def test_detects_changes(self):
        p = self.write("a.mp4")
        snap = fg.snapshot(p)
        self.assertTrue(fg.unchanged(p, snap))
        p.write_bytes(b"degisti")
        self.assertFalse(fg.unchanged(p, snap))

    def test_missing_file_snapshot(self):
        snap = fg.snapshot(self.dir / "yok.mp4")
        self.assertFalse(snap.exists)
        self.assertTrue(fg.unchanged(self.dir / "yok.mp4", snap))

    def test_deleted_original_counts_as_changed(self):
        p = self.write("a.mp4")
        snap = fg.snapshot(p)
        p.unlink()
        self.assertFalse(fg.unchanged(p, snap))


class UniquePathTests(Base):
    def test_free_name_is_kept(self):
        self.assertEqual(fg.unique_path(self.dir / "x.mp4"), self.dir / "x.mp4")

    def test_taken_names_get_a_counter(self):
        self.write("x.mp4")
        self.write("x_2.mp4")
        self.assertEqual(fg.unique_path(self.dir / "x.mp4"), self.dir / "x_3.mp4")


class WorkingCopyTests(Base):
    def test_copy_leaves_original_untouched_and_identical(self):
        src = self.write("klip.mp4", MP4)
        snap = fg.snapshot(src)
        copy = fg.working_copy(src)
        self.assertNotEqual(copy.path, src)
        self.assertEqual(copy.path.read_bytes(), MP4)
        self.assertTrue(fg.unchanged(src, snap))
        self.assertIn("_edit", copy.path.name)

    def test_never_overwrites_an_existing_copy(self):
        src = self.write("klip.mp4", MP4)
        first = fg.working_copy(src)
        first.path.write_bytes(b"kullanici emegi")
        second = fg.working_copy(src)
        self.assertNotEqual(first.path, second.path)
        self.assertEqual(first.path.read_bytes(), b"kullanici emegi")

    def test_copy_into_another_folder(self):
        src = self.write("klip.mp4", MP4)
        out = self.dir / "calisma"
        copy = fg.working_copy(src, out)
        self.assertEqual(copy.path.parent, out)

    def test_refuses_missing_directories_and_secrets(self):
        with self.assertRaises(fg.FileSafetyError):
            fg.working_copy(self.dir / "yok.mp4")
        with self.assertRaises(fg.FileSafetyError):
            fg.working_copy(self.dir)
        with self.assertRaises(fg.FileSafetyError):
            fg.working_copy(self.write(".env", b"K=1"))

    def test_corrupt_copy_is_detected_and_removed(self):
        src = self.write("klip.mp4", MP4)
        real = fg.shutil.copy2
        calls = []

        def bad(a, b, **kw):
            calls.append(b)
            Path(b).write_bytes(b"bozuk")

        fg.shutil.copy2 = bad
        try:
            with self.assertRaises(fg.FileSafetyError):
                fg.working_copy(src)
        finally:
            fg.shutil.copy2 = real
        self.assertFalse(Path(calls[0]).exists())


class OutputTargetTests(Base):
    def test_free_target_is_accepted(self):
        out = fg.check_output_target(self.dir / "yeni.mp4")
        self.assertEqual(out, self.dir / "yeni.mp4")

    def test_existing_target_is_refused_with_a_free_suggestion(self):
        self.write("var.mp4")
        with self.assertRaises(fg.FileSafetyError) as ctx:
            fg.check_output_target(self.dir / "var.mp4")
        self.assertIn("var_2.mp4", str(ctx.exception))

    def test_explicit_overwrite_is_allowed_for_non_source(self):
        self.write("var.mp4")
        self.assertEqual(fg.check_output_target(self.dir / "var.mp4", overwrite=True), self.dir / "var.mp4")

    def test_output_can_never_be_the_source_even_with_overwrite(self):
        src = self.write("kaynak.mp4")
        for variant in (src, self.dir / ".." / self.dir.name / "kaynak.mp4"):
            with self.assertRaises(fg.FileSafetyError):
                fg.check_output_target(variant, source=src, overwrite=True)

    def test_missing_parent_folder_is_refused(self):
        with self.assertRaises(fg.FileSafetyError):
            fg.check_output_target(self.dir / "yok" / "a.mp4")


class VerifyExportTests(Base):
    def verify(self, path, **kw):
        return fg.verify_export(path, sleep=lambda s: None, **kw)

    def test_valid_video_passes(self):
        started = time.time() - 1
        res = self.verify(self.write("o.mp4", MP4), started_at=started)
        self.assertTrue(res.ok, res.problems)

    def test_missing_output_fails(self):
        res = self.verify(self.dir / "o.mp4", started_at=0)
        self.assertFalse(res.ok)
        self.assertIn("yok", " ".join(res.problems))

    def test_empty_output_fails(self):
        self.assertFalse(self.verify(self.write("o.mp4", b""), started_at=0).ok)

    def test_stale_file_from_before_the_run_fails(self):
        p = self.write("o.mp4", MP4)
        os.utime(p, (time.time() - 3600, time.time() - 3600))
        res = self.verify(p, started_at=time.time() - 5)
        self.assertFalse(res.ok)
        self.assertIn("eski", " ".join(res.problems))

    def test_wrong_content_for_the_extension_fails(self):
        res = self.verify(self.write("o.mp4", b"bu bir video degil, duz metin" * 3), started_at=0)
        self.assertFalse(res.ok)

    def test_png_passes_and_mismatch_between_ext_and_content_fails(self):
        self.assertTrue(self.verify(self.write("a.png", PNG), started_at=0).ok)
        self.assertFalse(self.verify(self.write("b.png", MP4), started_at=0).ok)

    def test_still_growing_file_fails(self):
        p = self.write("o.mp4", MP4)
        sizes = iter([100, 200])
        res = fg.verify_export(p, started_at=0, sleep=lambda s: None, size_of=lambda path: next(sizes))
        self.assertFalse(res.ok)
        self.assertIn("yazılıyor", " ".join(res.problems))

    def test_minimum_size(self):
        self.assertFalse(self.verify(self.write("o.mp4", MP4), started_at=0, min_bytes=10_000).ok)

    def test_unknown_extension_passes_with_a_warning(self):
        res = self.verify(self.write("o.xyz", b"abc"), started_at=0)
        self.assertTrue(res.ok)
        self.assertTrue(res.warnings)

    def test_report_text_states_the_result(self):
        self.assertIn("doğrulandı", self.verify(self.write("o.mp4", MP4), started_at=0).report())
        self.assertIn("doğrulanamadı", self.verify(self.dir / "yok.mp4", started_at=0).report())


if __name__ == "__main__":
    unittest.main()
