"""P2-2: registry integrity + hermetic tests for tools that had no test at all.

Everything runs offline against temp directories: no network, no desktop
control, no real Gemini/WhatsApp.  ``test_every_tool_has_test_evidence`` makes
a newly added tool fail until it is exercised or consciously listed.
"""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.dynamic_tools import discover, register_all  # noqa: E402
from core.tool_registry import ToolRegistry  # noqa: E402
from engines.system.files import Workspace  # noqa: E402

# Static tools whose handlers talk to the network / calendar / memory / media
# and therefore cannot run offline here.  Their declaration, risk class and
# dispatch branch are pinned below instead.
STATIC_RISK = {
    "get_weather": "read",
    "get_calendar_events": "read",
    "add_calendar_event": "write",
    "get_reminders": "read",
    "add_reminder": "write",
    "play_media": "write",
    "get_youtube_channel_report": "read",
    "save_memory": "write",
    "verify_project": "write",
}

EXERCISED_HERE = {
    "find_highlights",
    "export_premiere_xml",
    "export_after_effects_script",
    "draft_list",
    "draft_update",
    "draft_prepare",
    "content_calendar",
    "git_branch",
    "feed_sources",
    "kb_status",
    "get_local_time",
    "move_window",
    "system_status",
    "workspace_list",
    "file_list",
    "file_search",
    "file_move",
    "file_undo",
}


def declarations():
    import main

    return main.TOOL_DECLARATIONS


class RegistryIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.static = [d["name"] for d in declarations()]
        cls.report = discover()
        cls.dynamic = [t.name for t in cls.report.tools]

    def test_discovery_has_no_import_errors(self):
        self.assertEqual(self.report.errors, {})

    def test_names_are_unique_across_static_and_dynamic(self):
        everything = self.static + self.dynamic
        self.assertEqual(len(everything), len(set(everything)))

    def test_registry_count_is_static_plus_dynamic(self):
        registry = ToolRegistry.from_declarations(declarations())
        register_all(registry, self.report.tools)
        self.assertEqual(len(registry.names()), len(self.static) + len(self.dynamic))

    def test_count_matches_what_the_prompt_documents(self):
        prompt = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
        lines = [ln for ln in prompt.splitlines() if ln.startswith("- ")]
        documented = set()
        for ln in lines:
            head = ln[2:].split(":", 1)[0]
            documented.update(n.strip() for n in head.split("/"))
        missing = sorted((set(self.static) | set(self.dynamic)) - documented)
        self.assertEqual(missing, [])

    def test_every_tool_is_well_formed(self):
        for tool in self.report.tools:
            with self.subTest(tool=tool.name):
                self.assertTrue(callable(tool.handler))
                self.assertTrue(tool.description.strip())
                self.assertEqual(tool.parameters.get("type"), "OBJECT")
                self.assertIn(tool.risk, {"read", "write", "high", "critical"})
                self.assertGreater(tool.timeout_s, 0)
        for decl in declarations():
            with self.subTest(tool=decl["name"]):
                self.assertTrue(decl["description"].strip())

    def test_static_tools_without_offline_handlers_keep_their_risk_class(self):
        registry = ToolRegistry.from_declarations(declarations())
        for name, risk in STATIC_RISK.items():
            with self.subTest(tool=name):
                self.assertEqual(registry.get(name).risk_level, risk)

    def test_every_tool_has_test_evidence(self):
        sources = {
            p.name: p.read_text(encoding="utf-8", errors="ignore")
            for p in (ROOT / "tests").glob("test_*.py")
            if p.name != Path(__file__).name
        }
        uncovered = []
        for name in self.static + self.dynamic:
            if name in STATIC_RISK or name in EXERCISED_HERE:
                continue
            pattern = re.compile(r"\b" + re.escape(name) + r"\b")
            if not any(pattern.search(text) for text in sources.values()):
                uncovered.append(name)
        self.assertEqual(
            uncovered,
            [],
            "new tools need a test (or an entry in this file's lists)",
        )

    def test_the_lists_here_name_only_real_tools(self):
        real = set(self.static) | set(self.dynamic)
        self.assertEqual((set(STATIC_RISK) | EXERCISED_HERE) - real, set())


class Hermetic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "ws"
        self.root.mkdir()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        env = patch.dict(os.environ, {"JARVIS_DATA_DIR": str(self.data)})
        env.start()
        self.addCleanup(env.stop)
        self.roots: list[str] = [str(self.root)]
        self.ws = Workspace(
            lambda: list(self.roots),
            lambda roots: self.roots.__init__(roots),  # type: ignore[misc]
            journal_path=self.data / "journal.json",
        )
        from tools import system_tools

        p = patch.object(system_tools, "workspace", return_value=self.ws)
        p.start()
        self.addCleanup(p.stop)
        self.system_tools = system_tools


class WorkspaceFileToolTests(Hermetic):
    def test_workspace_list_shows_roots_or_the_empty_hint(self):
        self.assertIn(str(self.root), self.system_tools.workspace_list({}))
        self.roots.clear()
        self.assertIn("tanımlı değil", self.system_tools.workspace_list({}))

    def test_file_list_and_search(self):
        (self.root / "a.txt").write_text("x", encoding="utf-8")
        (self.root / "sub").mkdir()
        (self.root / "sub" / "b.md").write_text("y", encoding="utf-8")
        listing = self.system_tools.file_list({"path": "."})
        self.assertIn("a.txt", listing)
        found = self.system_tools.file_search({"pattern": "*.md"})
        self.assertIn("b.md", found)
        self.assertNotIn("a.txt", found)

    def test_file_list_refuses_a_path_outside_the_workspace(self):
        outside = str(Path(self.tmp.name))
        self.assertTrue(
            self.system_tools.file_list({"path": outside}).startswith("Hata")
        )

    def test_file_move_then_undo_restores_the_file(self):
        src = self.root / "a.txt"
        src.write_text("x", encoding="utf-8")
        self.system_tools.file_move({"src": "a.txt", "dst": "b.txt"})
        self.assertFalse(src.exists())
        self.assertTrue((self.root / "b.txt").exists())
        self.system_tools.file_undo({})
        self.assertTrue(src.exists())
        self.assertFalse((self.root / "b.txt").exists())

    def test_file_move_never_overwrites_and_never_leaves_the_workspace(self):
        (self.root / "a.txt").write_text("1", encoding="utf-8")
        (self.root / "b.txt").write_text("2", encoding="utf-8")
        self.assertTrue(
            self.system_tools.file_move({"src": "a.txt", "dst": "b.txt"}).startswith(
                "Hata"
            )
        )
        self.assertEqual((self.root / "b.txt").read_text(encoding="utf-8"), "2")
        escape = str(Path(self.tmp.name) / "evil.txt")
        self.assertTrue(
            self.system_tools.file_move({"src": "a.txt", "dst": escape}).startswith(
                "Hata"
            )
        )
        self.assertTrue((self.root / "a.txt").exists())

    def test_file_undo_with_nothing_to_undo_does_not_crash(self):
        self.assertIsInstance(self.system_tools.file_undo({}), str)


class SystemToolTests(Hermetic):
    def test_system_status_returns_text(self):
        self.assertTrue(self.system_tools.system_status({}).strip())

    def test_move_window_reports_a_missing_window_without_moving_anything(self):
        with (
            patch.object(
                self.system_tools, "_one_window", return_value=(None, "Hata: yok")
            ),
            patch.object(self.system_tools.windows, "move_window_to_monitor") as move,
        ):
            result = self.system_tools.move_window_tool({"window": "x", "monitor": 1})
        self.assertEqual(result, "Hata: yok")
        move.assert_not_called()

    def test_move_window_passes_monitor_and_maximize(self):
        win = type("W", (), {"hwnd": 42})()
        with (
            patch.object(self.system_tools, "_one_window", return_value=(win, "")),
            patch.object(
                self.system_tools.windows, "move_window_to_monitor", return_value="ok"
            ) as move,
        ):
            result = self.system_tools.move_window_tool(
                {"window": "x", "monitor": 1, "maximize": True}
            )
        self.assertEqual(result, "ok")
        move.assert_called_once_with(42, 1, True)

    def test_local_time_is_text(self):
        from tools import local_tools

        self.assertTrue(local_tools.get_local_time({}).strip())


class CreatorToolTests(Hermetic):
    def setUp(self):
        super().setUp()
        from tools import creator_tools

        creator_tools._store.cache_clear()
        self.addCleanup(creator_tools._store.cache_clear)
        self.creator = creator_tools

    def test_find_highlights_reads_a_subtitle_file_inside_the_workspace(self):
        srt = (
            "1\n00:00:00,000 --> 00:00:04,000\nBu çok önemli bir anahtar nokta\n\n"
            "2\n00:00:05,000 --> 00:00:09,000\nSıradan bir cümle\n"
        )
        (self.root / "s.srt").write_text(srt, encoding="utf-8")
        out = self.creator.find_highlights({"subtitle_path": "s.srt", "count": 1})
        self.assertNotIn("Hata", out)
        self.assertTrue(out.startswith("1."))

    def test_find_highlights_rejects_a_missing_or_foreign_file(self):
        self.assertTrue(
            self.creator.find_highlights({"subtitle_path": "yok.srt"}).startswith(
                "Hata"
            )
        )

    def test_exports_write_inside_the_workspace_only(self):
        (self.root / "v.mp4").write_bytes(b"x")
        clips = '[{"path": "v.mp4", "start": 0, "end": 2}]'
        xml = self.creator.export_premiere_xml({"clips_json": clips, "out": "o.xml"})
        self.assertIn("XML yazıldı", xml)
        self.assertTrue((self.root / "o.xml").exists())
        jsx = self.creator.export_after_effects_script(
            {"clips_json": clips, "out": "o.jsx"}
        )
        self.assertIn("otomatik çalıştırılmaz", jsx)
        outside = str(Path(self.tmp.name) / "evil.xml")
        self.assertTrue(
            self.creator.export_premiere_xml(
                {"clips_json": clips, "out": outside}
            ).startswith("Hata")
        )

    def test_draft_lifecycle_never_publishes(self):
        self.assertEqual(self.creator.draft_list({}), "Taslak yok.")
        (self.root / "v.mp4").write_bytes(b"x")
        created = self.creator.draft_create({"title": "Deneme", "video": "v.mp4"})
        self.assertIn("Yayınlanmadı", created)
        found = re.search(r"Taslak oluşturuldu: (\S+)", created)
        self.assertIsNotNone(found)
        draft_id = found.group(1)  # type: ignore[union-attr]
        self.assertIn(draft_id, self.creator.draft_list({}))
        updated = self.creator.draft_update(
            {"draft_id": draft_id, "scheduled": "2030-01-02T10:00"}
        )
        self.assertIn("güncellendi", updated)
        self.assertIn("2030-01-02", self.creator.content_calendar({}))
        prepared = self.creator.draft_prepare({"draft_id": draft_id})
        self.assertIn("onayınız gerekir", prepared)

    def test_draft_tools_report_unknown_ids_without_crashing(self):
        self.assertTrue(
            self.creator.draft_update({"draft_id": "yok"}).startswith("Hata")
        )
        self.assertTrue(
            self.creator.draft_prepare({"draft_id": "yok"}).startswith("Hata")
        )

    def test_empty_calendar_message(self):
        self.assertEqual(self.creator.content_calendar({}), "Planlı içerik yok.")


class FeedKnowledgeGitTests(Hermetic):
    def test_feed_sources_lists_nothing_then_a_proposal(self):
        from tools import feed_tools

        feed_tools._sources.cache_clear()
        self.addCleanup(feed_tools._sources.cache_clear)
        self.assertEqual(feed_tools.feed_sources({}), "Kayıtlı besleme kaynağı yok.")
        feed_tools.feed_source_propose({"url": "https://example.com/feed.xml"})
        listing = feed_tools.feed_sources({})
        self.assertIn("https://example.com/feed.xml", listing)
        self.assertNotIn("[approved]", listing)

    def test_kb_status_needs_a_project_and_reports_counts(self):
        from core.knowledge import KnowledgeBase
        from tools import knowledge_tools

        kb = KnowledgeBase(self.data / "kb.db")
        self.addCleanup(kb.close)
        no_project = SimpleNamespace(state={})
        with (
            patch.object(knowledge_tools, "_kb", return_value=kb),
            patch("core.runtime.get", return_value=no_project),
        ):
            self.assertTrue(knowledge_tools.kb_status({}).startswith("Hata"))
            out = knowledge_tools.kb_status({"project": "demo"})
        self.assertIn("0 dosya", out)

    def _git(self, *args, **kw):
        return subprocess.run(*args, **kw)  # noqa: S603 - fixed git argv, temp repo

    def test_git_branch_creates_a_branch_in_a_workspace_repo(self):
        from tools import dev_tools

        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        self._git([*git, "init", "-q"], cwd=self.root, check=True)
        (self.root / "f.txt").write_text("x", encoding="utf-8")
        self._git([*git, "add", "."], cwd=self.root, check=True)
        self._git([*git, "commit", "-qm", "i"], cwd=self.root, check=True)
        out = dev_tools.git_branch({"path": ".", "name": "wp/deneme"})
        self.assertNotIn("Hata", out)
        branches = self._git(
            [*git, "branch", "--list"], cwd=self.root, capture_output=True, text=True
        ).stdout
        self.assertIn("wp/deneme", branches)

    def test_git_branch_refuses_a_path_outside_the_workspace(self):
        from tools import dev_tools

        out = dev_tools.git_branch({"path": str(self.tmp.name), "name": "wp/x"})
        self.assertTrue(out.startswith("Hata"))


if __name__ == "__main__":
    unittest.main()
