"""HUD V2.1 phase B: page data comes from real sources and never invents values."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import audit as audit_mod
from core.knowledge import KnowledgeBase
from engines.system.files import Workspace
from hud import page_data
from hud.viewmodel import HudViewModel
from tests.test_hud import make_runtime

SECRET = "AIza" + "Sy" + "FAKE" * 8


def rows_of(page, key):
    return next(s for s in page["sections"] if s["key"] == key)["rows"]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        env = patch.dict(
            os.environ, {"JARVIS_DATA_DIR": str(Path(self.dir.name) / "data")}
        )
        env.start()
        self.addCleanup(env.stop)
        self.runtime = make_runtime(self.dir.name)
        self.addCleanup(self.runtime.close)
        self.roots = [self.dir.name]
        self.ws = Workspace(lambda: list(self.roots), lambda r: None)
        self.ui = SimpleNamespace(_jarvis_state="LISTENING", muted=False, paused=False)
        self.vm = HudViewModel(self.runtime, self.ui, workspace=self.ws)


class TasksTests(Base):
    def test_sections_reflect_the_job_store(self):
        store = self.runtime.store
        run = store.create("x", "çalışan görev", {}, 5, "default")
        store.set_status(run, "running")
        wait = store.create("x", "bekleyen görev", {}, 3, "default")
        done = store.create("x", "biten görev", {}, 5, "default")
        store.set_status(done, "running")
        store.set_status(done, "completed")
        page = page_data.tasks_data(self.vm)
        self.assertEqual([r[0] for r in rows_of(page, "running")], [run])
        self.assertEqual([r[0] for r in rows_of(page, "queue")], [wait])
        self.assertIn(done, [r[0] for r in rows_of(page, "history")])
        self.assertEqual(dict((a, b) for a, b, _ in page["summary"])["Çalışan"], "1")

    def test_empty_store_says_so_instead_of_inventing_rows(self):
        page = page_data.tasks_data(self.vm)
        for key in ("running", "queue", "history"):
            self.assertEqual(rows_of(page, key), [])

    def test_unreadable_store_reports_unavailable(self):
        with patch.object(self.vm, "active_tasks", side_effect=OSError):
            page = page_data.tasks_data(self.vm)
        self.assertIn("Unavailable", " ".join(page["notes"]))
        self.assertEqual(page["sections"], [])

    def test_task_detail_lines_for_unknown_job(self):
        self.assertEqual(
            page_data.task_detail_lines(self.vm, "yok"), ["Görev bulunamadı."]
        )


class ToolsTests(Base):
    def test_one_row_per_registered_tool_with_real_risk(self):
        page = page_data.tools_data(self.vm)
        rows = rows_of(page, "tools")
        names = sorted(self.runtime.registry.names())
        self.assertEqual(sorted(r[0] for r in rows), names)
        self.assertEqual(
            dict((a, b) for a, b, _ in page["summary"])["Toplam araç"], str(len(names))
        )
        by_name = {r[0]: r for r in rows}
        self.assertEqual(by_name["youtube_publish"][3], "critical")
        self.assertEqual(by_name["youtube_publish"][5], "evet")
        self.assertEqual(by_name["get_local_time"][5], "hayır")

    def test_every_tool_has_a_real_category(self):
        page = page_data.tools_data(self.vm)
        cats = {r[2] for r in rows_of(page, "tools")}
        self.assertNotIn("Uncategorized", cats)
        self.assertLessEqual(cats, set(page_data.CATEGORIES))

    def test_static_tools_are_categorised_too(self):
        import main

        for decl in main.TOOL_DECLARATIONS:
            with self.subTest(tool=decl["name"]):
                self.assertIn(
                    page_data.category_of(decl["name"], None), page_data.CATEGORIES
                )

    def test_feature_gated_and_unconfigured_tools_are_not_shown_available(self):
        with patch.dict(os.environ, {"JARVIS_FEATURE_FEED_NETWORK": "0"}):
            self.assertIn(
                "Disabled", page_data.tool_status("feed_read", "read", youtube=True)[0]
            )
        self.assertIn(
            "Not configured",
            page_data.tool_status("youtube_analytics", "read", youtube=False)[0],
        )
        self.assertEqual(
            page_data.tool_status("youtube_analytics", "read", youtube=None)[0],
            "Not verified",
        )
        self.assertEqual(
            page_data.tool_status("file_trash", "high", youtube=True)[0],
            "Requires Approval",
        )
        self.assertEqual(
            page_data.tool_status("get_local_time", "read", youtube=True)[0],
            "Available",
        )

    def test_last_use_and_error_come_from_the_history(self):
        history = self.runtime.history  # the runtime's own persistent history
        history.record(
            {
                "task_id": "t1",
                "tool_name": "get_local_time",
                "args": {},
                "status": "failed",
                "error": "Hata: boom",
                "created_at": time.time(),
                "finished_at": time.time(),
            }
        )
        row = {r[0]: r for r in rows_of(page_data.tools_data(self.vm), "tools")}[
            "get_local_time"
        ]
        self.assertNotEqual(row[7], "—")
        self.assertIn("boom", row[8])

    def test_page_never_claims_tests_verified(self):
        notes = " ".join(page_data.tools_data(self.vm)["notes"])
        self.assertIn("Not verified", notes)


class LogsTests(Base):
    def write(self, *entries):
        directory = Path(self.dir.name) / "audit"
        directory.mkdir(exist_ok=True)
        day = time.strftime("%Y-%m-%d")
        (directory / f"audit-{day}.jsonl").write_text(
            "\n".join(json.dumps(e) for e in entries) + "\nnot json\n", encoding="utf-8"
        )
        self.vm.audit_dir = lambda: directory  # type: ignore[method-assign]

    def test_events_are_listed_newest_first_with_outcome(self):
        self.write(
            {
                "ts": 1,
                "event": "policy",
                "tool": "dev_patch",
                "risk": "high",
                "action": "confirm",
                "reason": "Yüksek riskli işlem",
                "args": {"path": SECRET},
            },
            {
                "ts": 2,
                "event": "approval",
                "tool": "dev_patch",
                "approved": False,
                "outcome": "timeout",
            },
        )
        page = page_data.logs_data(self.vm)
        rows = rows_of(page, "logs")
        self.assertEqual(rows[0][2], "approval")
        self.assertIn("timeout", rows[0][6])
        self.assertEqual(rows[1][2], "policy")

    def test_args_and_secrets_never_reach_the_page(self):
        self.write(
            {
                "ts": 1,
                "event": "policy",
                "tool": "x",
                "risk": "write",
                "action": "allow",
                "reason": f"anahtar {SECRET}",
                "args": {"api_key": SECRET, "path": "C:\\gizli\\a.txt"},
            }
        )
        page = page_data.logs_data(self.vm)
        self.assertNotIn(SECRET, repr(page))
        self.assertNotIn("gizli", repr(page))

    def test_filters(self):
        self.write(
            {
                "ts": 1,
                "event": "policy",
                "tool": "a_tool",
                "risk": "read",
                "action": "allow",
            },
            {
                "ts": 2,
                "event": "approval",
                "tool": "b_tool",
                "approved": True,
                "outcome": "approved",
            },
            {
                "ts": 3,
                "event": "policy",
                "tool": "b_tool",
                "risk": "high",
                "action": "confirm",
            },
        )
        self.assertEqual(
            len(rows_of(page_data.logs_data(self.vm, event="approval"), "logs")), 1
        )
        self.assertEqual(
            len(rows_of(page_data.logs_data(self.vm, tool="B_TOOL"), "logs")), 2
        )
        self.assertEqual(
            len(rows_of(page_data.logs_data(self.vm, risk="high"), "logs")), 1
        )

    def test_missing_directory_is_empty_not_a_crash(self):
        self.vm.audit_dir = lambda: Path(self.dir.name) / "nope"  # type: ignore[method-assign]
        self.assertEqual(rows_of(page_data.logs_data(self.vm), "logs"), [])
        self.assertEqual(audit_mod.read_events(Path(self.dir.name) / "nope"), [])

    def test_unknown_audit_dir_is_unavailable(self):
        self.vm.audit_dir = lambda: None  # type: ignore[method-assign]
        self.assertIn("Unavailable", " ".join(page_data.logs_data(self.vm)["notes"]))


class AiCoreTests(Base):
    def test_only_gemini_is_implemented_and_others_say_not_implemented(self):
        page = page_data.ai_core_data(self.vm)
        states = {r[0]: r[2] for r in rows_of(page, "providers")}
        self.assertEqual(states["gemini"], "Implemented")
        for name in ("anthropic", "openai", "groq", "ollama"):
            self.assertEqual(states[name], "Not implemented")

    def test_key_value_is_never_shown_only_presence(self):
        with (
            patch("app_config.has_gemini_api_key", return_value=True),
            patch("app_config.get_app_config_value", return_value=SECRET),
        ):
            page = page_data.ai_core_data(self.vm)
        self.assertNotIn(SECRET, repr(page))
        self.assertEqual(
            dict((a, b) for a, b, _ in page["summary"])["API anahtarı"], "kayıtlı"
        )

    def test_unreadable_key_is_not_verified(self):
        with patch("app_config.has_gemini_api_key", side_effect=OSError):
            page = page_data.ai_core_data(self.vm)
        self.assertEqual(
            dict((a, b) for a, b, _ in page["summary"])["API anahtarı"], "Not verified"
        )

    def test_budget_and_models_are_the_real_ones(self):
        page = page_data.ai_core_data(self.vm)
        self.assertEqual(
            {r[0] for r in rows_of(page, "models")}, set(self.runtime.llm.router.models)
        )
        self.assertEqual(len(rows_of(page, "budget")), 3)

    def test_connection_is_never_claimed_verified(self):
        page = page_data.ai_core_data(self.vm)
        level = {a: c for a, _b, c in page["summary"]}["Bağlantı"]
        self.assertEqual(level, "unknown")
        self.assertIn("ayrı onay", " ".join(page["notes"]))


class WorkspaceTests(Base):
    def test_roots_listing_and_attachments(self):
        (Path(self.dir.name) / "notlar.txt").write_text("x", encoding="utf-8")
        page = page_data.workspace_data(self.vm)
        self.assertEqual([r[0] for r in rows_of(page, "roots")], [self.dir.name])
        self.assertTrue(any("notlar.txt" in r[1] for r in rows_of(page, "files")))

    def test_no_root_says_so(self):
        self.roots.clear()
        page = page_data.workspace_data(self.vm)
        self.assertEqual(rows_of(page, "roots"), [])
        self.assertEqual(rows_of(page, "files"), [])

    def test_credential_files_are_not_listed(self):
        (Path(self.dir.name) / ".env").write_text("K=V", encoding="utf-8")
        listing = " ".join(
            r[1] for r in rows_of(page_data.workspace_data(self.vm), "files")
        )
        self.assertNotIn(".env", listing)


class KnowledgeTests(Base):
    def test_no_index_is_empty_and_does_not_create_the_database(self):
        page = page_data.knowledge_data(self.vm)
        self.assertEqual(rows_of(page, "scopes"), [])
        self.assertFalse((Path(self.dir.name) / "data" / "knowledge.db").exists())

    def test_counts_come_from_the_index(self):
        root = Path(self.dir.name) / "proje"
        root.mkdir()
        (root / "a.md").write_text("merhaba dünya " * 20, encoding="utf-8")
        data = Path(self.dir.name) / "data"
        data.mkdir(exist_ok=True)
        kb = KnowledgeBase(data / "knowledge.db")
        kb.index(root, "project:demo")
        kb.close()
        self.runtime.state["active_project"] = "demo"
        page = page_data.knowledge_data(self.vm)
        row = {r[0]: r for r in rows_of(page, "scopes")}["project:demo"]
        self.assertEqual(row[2], "1")

    def test_unreadable_index_is_unavailable(self):
        with patch.object(self.vm, "knowledge_rows", return_value=None):
            self.assertIn(
                "Unavailable", " ".join(page_data.knowledge_data(self.vm)["notes"])
            )


class MemoryTests(Base):
    def test_pending_and_trusted_are_separated_and_values_masked(self):
        memory = self.runtime.memory
        scope = self.runtime.active_scope()
        memory.put(scope, "tercih", "mavi renk")
        page = page_data.memory_data(self.vm)
        self.assertEqual(
            len(rows_of(page, "pending")) + len(rows_of(page, "items")) >= 1, True
        )
        memory.put(scope, "sir", f"anahtar {SECRET}")
        self.assertNotIn(SECRET, repr(page_data.memory_data(self.vm)))

    def test_search_filters(self):
        scope = self.runtime.active_scope()
        self.runtime.memory.put(scope, "a", "elma armut")
        self.runtime.memory.put(scope, "b", "kiraz")
        rows = rows_of(page_data.memory_data(self.vm, "kiraz"), "items")
        self.assertEqual([r[2] for r in rows], ["b"])


class RoutinesAndAgentsTests(Base):
    def setUp(self):
        super().setUp()
        from core import routines

        routines.shared_store.cache_clear()  # process-wide cache: isolate per test
        self.addCleanup(routines.shared_store.cache_clear)

    def test_scheduler_off_is_stated_and_no_next_run_is_invented(self):
        from core import routines
        from core.tool_registry import ToolSpec

        store = routines.shared_store()
        spec = ToolSpec("get_local_time", "", {}, risk_level="read")
        routine = store.propose(
            "kontrol",
            [routines.Step("get_local_time", {})],
            lambda _n: spec,
            every_minutes=60,
            max_runs_per_day=2,
        )
        store.approve(routine.id)
        with patch.dict(os.environ, {"JARVIS_FEATURE_ROUTINES": "0"}):
            page = page_data.routines_data(self.vm)
        self.assertIn(
            "Disabled", dict((a, b) for a, b, _ in page["summary"])["Scheduler"]
        )
        self.assertEqual(
            rows_of(page, "routines")[0][-1],
            "Scheduler unavailable",
            rows_of(page, "routines"),
        )
        self.assertIn("ÇALIŞMAZ", " ".join(page["notes"]))

    def test_pending_routine_is_not_shown_as_running(self):
        from core import routines
        from core.tool_registry import ToolSpec

        store = routines.shared_store()
        spec = ToolSpec("get_local_time", "", {}, risk_level="read")
        store.propose("x", [routines.Step("get_local_time", {})], lambda _n: spec)
        with patch.dict(os.environ, {"JARVIS_FEATURE_ROUTINES": "1"}):
            row = rows_of(page_data.routines_data(self.vm), "routines")[0]
        self.assertEqual(row[2], "pending")
        self.assertEqual(row[-1], "—")

    def test_agents_page_shows_real_lanes_and_no_fake_agents(self):
        page = page_data.agents_data(self.vm)
        lanes = {r[0]: r for r in rows_of(page, "lanes")}
        self.assertEqual(set(lanes), set(self.runtime.jobs.limits))
        self.assertEqual(rows_of(page, "agents"), [])
        self.assertIn("Not configured", repr(page))
        self.assertIn("ajan", page["intro"])

    def test_lane_counts_follow_the_store(self):
        job = self.runtime.store.create("x", "g", {}, 5, "gpu")
        self.runtime.store.set_status(job, "running")
        lanes = {r[0]: r for r in rows_of(page_data.agents_data(self.vm), "lanes")}
        self.assertEqual(lanes["gpu"][3], "1")

    def test_future_agents_are_listed_when_a_registry_exists(self):
        self.runtime.agents = [{"name": "Research", "state": "Standby", "task": "—"}]  # type: ignore[attr-defined]
        page = page_data.agents_data(self.vm)
        self.assertEqual([r[0] for r in rows_of(page, "agents")], ["Research"])


class RegistryTests(unittest.TestCase):
    def test_every_page_has_a_provider_and_only_built_pages_are_registered(self):
        from hud import nav

        self.assertEqual(
            set(page_data.PAGE_DATA) | {"command_center", "settings"},
            {i.key for i in nav.NAV_ITEMS},
        )


if __name__ == "__main__":
    unittest.main()
