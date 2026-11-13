"""Phase 5.3-5.5: video / photo / creator workflow plans over installed apps (no editor is built)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.desktop.workflows import WorkflowError, plan_workflow
from tests.test_app_registry import GIMP, PREMIERE, RESOLVE, sources
from engines.desktop.apps import AppRegistry


def reg(*pairs):
    files = [p for _, p in pairs]
    r = AppRegistry(sources(files=files, app_paths={k: v for k, v in pairs}))
    r.scan()
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.video = self.dir / "klip.mp4"
        self.video.write_bytes(b"v")
        self.photo = self.dir / "foto.png"
        self.photo.write_bytes(b"p")


class VideoPlanTests(Base):
    def test_plan_picks_an_installed_editor_and_works_on_a_copy(self):
        plan = plan_workflow("video", "renk düzeltme", self.video,
                             reg(("resolve.exe", RESOLVE), ("adobe premiere pro.exe", PREMIERE)))
        self.assertEqual(getattr(plan.app, "key", None), "davinci_resolve")
        self.assertNotEqual(plan.work_path, self.video)
        self.assertNotEqual(plan.output_path, self.video)
        self.assertEqual(plan.steps[0].tool, "prepare_edit_copy")
        self.assertEqual(plan.steps[-1].tool, "verify_export_file")

    def test_missing_editor_is_reported_and_never_assumed(self):
        plan = plan_workflow("video", "renk düzeltme", self.video, reg(("gimp-2.10.exe", GIMP)))
        self.assertIsNone(plan.app)
        text = plan.render()
        self.assertIn("kurulu değil", text.lower())
        self.assertNotIn("Premiere Pro'da", text)

    def test_headless_cut_and_vertical_use_existing_tools(self):
        plan = plan_workflow("video", "dikey 9:16 shorts", self.video, reg())
        tools = [s.tool for s in plan.steps if s.tool]
        self.assertIn("video_to_vertical", tools)
        self.assertIsNone(plan.app)  # ffmpeg route does not need an editor

    def test_desktop_steps_are_flagged_as_needing_approval(self):
        plan = plan_workflow("video", "montaj timeline", self.video, reg(("adobe premiere pro.exe", PREMIERE)))
        gui = [s for s in plan.steps if s.tool in ("desktop_launch_app", "desktop_act")]
        self.assertTrue(gui)
        self.assertTrue(all(s.needs_approval for s in gui))

    def test_output_never_collides_with_existing_files(self):
        (self.dir / "klip_edited.mp4").write_bytes(b"x")
        plan = plan_workflow("video", "kes", self.video, reg())
        self.assertNotEqual(plan.output_path.name, "klip_edited.mp4")
        self.assertFalse(plan.output_path.exists())

    def test_planning_creates_no_files(self):
        before = sorted(p.name for p in self.dir.iterdir())
        plan_workflow("video", "kes", self.video, reg(("resolve.exe", RESOLVE)))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)


class PhotoPlanTests(Base):
    def test_photo_plan_uses_a_photo_editor(self):
        plan = plan_workflow("photo", "katman metin", self.photo, reg(("gimp-2.10.exe", GIMP), ("resolve.exe", RESOLVE)))
        self.assertEqual(getattr(plan.app, "key", None), "gimp")
        self.assertEqual(plan.output_path.suffix, ".png")

    def test_no_photo_editor_installed(self):
        plan = plan_workflow("photo", "kırp", self.photo, reg(("resolve.exe", RESOLVE)))
        self.assertIsNone(plan.app)
        self.assertIn("kurulu değil", plan.render().lower())


class CreatorPlanTests(Base):
    def test_creator_plan_chains_existing_tools_and_never_publishes(self):
        plan = plan_workflow("creator", "shorts üret", self.video, reg())
        tools = [s.tool for s in plan.steps if s.tool]
        for expected in ("prepare_edit_copy", "video_cut", "video_to_vertical", "make_thumbnail",
                         "verify_export_file", "draft_create"):
            self.assertIn(expected, tools)
        self.assertNotIn("youtube_publish", tools)
        self.assertIn("yayın", plan.render().lower())

    def test_creator_plan_without_any_editor_still_works(self):
        self.assertIsNone(plan_workflow("creator", "shorts", self.video, reg()).app)


class ValidationTests(Base):
    def test_unknown_kind_and_missing_source(self):
        with self.assertRaises(WorkflowError):
            plan_workflow("audio", "x", self.video, reg())
        with self.assertRaises(WorkflowError):
            plan_workflow("video", "x", self.dir / "yok.mp4", reg())

    def test_secret_sources_are_refused(self):
        secret = self.dir / ".env"
        secret.write_bytes(b"K=1")
        with self.assertRaises(WorkflowError):
            plan_workflow("photo", "x", secret, reg())

    def test_render_lists_numbered_steps_and_the_original_is_named_protected(self):
        text = plan_workflow("video", "kes", self.video, reg()).render()
        self.assertIn("1.", text)
        self.assertIn("orijinal", text.lower())


class ToolTests(Base):
    def setUp(self):
        super().setUp()
        from unittest.mock import patch
        from tools import desktop_tools
        self.T = desktop_tools
        for p in (patch.object(desktop_tools, "_in_ws", lambda path, must_exist=True: str(path)),
                  patch.object(desktop_tools, "_registry", lambda: reg(("resolve.exe", RESOLVE)))):
            p.start()
            self.addCleanup(p.stop)

    def test_tool_risks(self):
        from core.dynamic_tools import discover
        tools = {t.name: t for t in discover("tools").tools}
        self.assertEqual(tools["plan_edit_workflow"].risk, "read")
        self.assertEqual(tools["verify_export_file"].risk, "read")
        self.assertEqual(tools["prepare_edit_copy"].risk, "write")

    def test_plan_tool_renders_without_creating_files(self):
        before = sorted(p.name for p in self.dir.iterdir())
        text = self.T.plan_edit_workflow({"kind": "video", "task": "renk", "src": str(self.video)})
        self.assertIn("DaVinci Resolve", text)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)

    def test_prepare_copy_tool_keeps_the_original(self):
        text = self.T.prepare_edit_copy({"src": str(self.video)})
        self.assertIn("Çalışma kopyası hazır", text)
        self.assertEqual(self.video.read_bytes(), b"v")
        self.assertTrue((self.dir / "klip_edit.mp4").exists())

    def test_errors_become_messages(self):
        self.assertTrue(self.T.plan_edit_workflow({"kind": "audio", "task": "x", "src": str(self.video)})
                        .startswith("Hata"))
        self.assertTrue(self.T.prepare_edit_copy({"src": str(self.dir / "yok.mp4")}).startswith("Hata"))
        self.assertTrue(self.T.verify_export_file({"path": str(self.dir / "yok.mp4")}).startswith("Çıktı doğrulanamadı"))

    def test_verify_tool_accepts_a_fresh_export(self):
        out = self.dir / "cikti.mp4"
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        self.assertIn("doğrulandı", self.T.verify_export_file({"path": str(out)}))


if __name__ == "__main__":
    unittest.main()
