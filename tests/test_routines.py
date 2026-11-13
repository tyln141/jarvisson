"""L3 routines: user-approved, bounded, reversible scheduled jobs that stop on any doubt."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.routines import RoutineError, RoutineScheduler, RoutineStore, Step
from core.tool_registry import ToolSpec

SPECS = {
    "sys_info": ToolSpec("sys_info", "", {}, "read"),
    "kb_index": ToolSpec("kb_index", "", {}, "write"),
    "file_mkdir": ToolSpec("file_mkdir", "", {}, "write"),
    "open_app": ToolSpec("open_app", "", {}, "write"),
    "dev_patch": ToolSpec("dev_patch", "", {}, "high"),
    "analyze_screen": ToolSpec("analyze_screen", "", {}, "read", taints_context=True),
    "delete_calendar_event": ToolSpec("delete_calendar_event", "", {}, "write"),
    "send_whatsapp_message": ToolSpec("send_whatsapp_message", "", {}, "write"),
}
DAY0 = 1_700_000_000.0


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "routines.json"
        self.store = RoutineStore(self.path)
        self.now = DAY0
        self.calls = []
        self.results = {}
        self.kill = False
        self.budget = True

    def run_step(self, tool, args):
        self.calls.append(tool)
        return self.results.get(tool, "tamam")

    def scheduler(self):
        return RoutineScheduler(self.store, self.run_step, clock=lambda: self.now, kill_switch=lambda: self.kill,
                                budget_ok=lambda: self.budget)

    def propose(self, steps=(("sys_info", {}),), **kw):
        return self.store.propose(kw.pop("name", "sabah"), [Step(t, a) for t, a in steps], SPECS.get, **kw)

    def approved(self, **kw):
        routine = self.propose(**kw)
        self.assertTrue(self.store.approve(routine.id))
        return routine


class ProposeTests(Base):
    def test_a_proposal_is_pending_and_never_runs(self):
        routine = self.propose()
        self.assertEqual(self.store.state_of(routine.id), "pending")
        self.assertEqual(self.scheduler().tick(), [])
        self.assertEqual(self.calls, [])

    def test_only_safe_tools_are_allowed(self):
        for tool in ("dev_patch", "analyze_screen", "delete_calendar_event", "send_whatsapp_message", "open_app",
                     "yok_arac"):
            with self.assertRaises(RoutineError, msg=tool):
                self.propose(((tool, {}),))

    def test_reversible_write_tools_and_reads_are_allowed(self):
        self.propose((("sys_info", {}), ("kb_index", {"project": "x"}), ("file_mkdir", {"path": "a"})))

    def test_limits(self):
        for kwargs in ({"every_minutes": 5}, {"every_minutes": 5000}, {"max_runs_per_day": 0},
                       {"max_runs_per_day": 100}):
            with self.assertRaises(RoutineError, msg=str(kwargs)):
                self.propose(**kwargs)
        with self.assertRaises(RoutineError):
            self.propose((("sys_info", {}),) * 6)
        with self.assertRaises(RoutineError):
            self.propose(())
        with self.assertRaises(RoutineError):
            self.propose(name=" ")
        with self.assertRaises(RoutineError):
            self.propose((("kb_index", {"x": "y" * 5000}),))


class ApprovalIntegrityTests(Base):
    def test_editing_the_file_after_approval_revokes_approval(self):
        routine = self.approved()
        text = self.path.read_text(encoding="utf-8")
        self.path.write_text(text.replace("sys_info", "kb_index"), encoding="utf-8")
        reloaded = RoutineStore(self.path)
        self.assertEqual(reloaded.state_of(routine.id), "pending")
        self.assertEqual(RoutineScheduler(reloaded, self.run_step, clock=lambda: self.now).tick(), [])

    def test_state_survives_a_restart(self):
        routine = self.approved()
        self.assertEqual(RoutineStore(self.path).state_of(routine.id), "approved")

    def test_corrupt_file_means_no_routines_not_a_crash(self):
        self.path.write_text("{kırık", encoding="utf-8")
        self.assertEqual(RoutineStore(self.path).list(), [])

    def test_disable_and_delete(self):
        routine = self.approved()
        self.assertTrue(self.store.disable(routine.id))
        self.assertEqual(self.scheduler().tick(), [])
        self.assertTrue(self.store.delete(routine.id))
        self.assertEqual(self.store.list(), [])


class SchedulerTests(Base):
    def test_due_routine_runs_its_steps_in_order(self):
        self.approved(steps=(("sys_info", {}), ("kb_index", {})), every_minutes=60)
        reports = self.scheduler().tick()
        self.assertEqual(self.calls, ["sys_info", "kb_index"])
        self.assertEqual(reports[0].status, "ok")

    def test_interval_is_respected(self):
        self.approved(every_minutes=60)
        sched = self.scheduler()
        sched.tick()
        self.now += 30 * 60
        self.assertEqual(sched.tick(), [])
        self.now += 31 * 60
        self.assertEqual(len(sched.tick()), 1)

    def test_daily_cap(self):
        self.approved(every_minutes=15, max_runs_per_day=2)
        sched = self.scheduler()
        for _ in range(5):
            sched.tick()
            self.now += 16 * 60
        self.assertEqual(len(self.calls), 2)
        self.now += 24 * 3600
        sched.tick()
        self.assertEqual(len(self.calls), 3)

    def test_failed_step_stops_the_routine(self):
        self.results["sys_info"] = "Hata: bozuk"
        self.approved(steps=(("sys_info", {}), ("kb_index", {})))
        report = self.scheduler().tick()[0]
        self.assertEqual(report.status, "failed")
        self.assertEqual(self.calls, ["sys_info"])

    def test_policy_refusals_count_as_failures(self):
        self.results["sys_info"] = "Güvenlik: işlem onaylanmadı"
        self.approved()
        self.assertEqual(self.scheduler().tick()[0].status, "failed")

    def test_an_exception_is_contained(self):
        def boom(tool, args):
            raise RuntimeError("x")

        self.approved()
        sched = RoutineScheduler(self.store, boom, clock=lambda: self.now)
        self.assertEqual(sched.tick()[0].status, "failed")

    def test_three_failures_disable_the_routine(self):
        self.results["sys_info"] = "Hata: x"
        routine = self.approved(every_minutes=15, max_runs_per_day=24)
        sched = self.scheduler()
        for _ in range(3):
            sched.tick()
            self.now += 16 * 60
        self.assertEqual(self.store.state_of(routine.id), "disabled")
        self.calls.clear()
        sched.tick()
        self.assertEqual(self.calls, [])

    def test_success_resets_the_failure_streak(self):
        routine = self.approved(every_minutes=15, max_runs_per_day=24)
        sched = self.scheduler()
        self.results["sys_info"] = "Hata: x"
        sched.tick()
        self.now += 16 * 60
        self.results["sys_info"] = "tamam"
        sched.tick()
        self.assertEqual(getattr(self.store.get(routine.id), "failures", None), 0)

    def test_kill_switch_and_budget_pressure_pause_everything(self):
        self.approved()
        self.kill = True
        self.assertEqual(self.scheduler().tick(), [])
        self.kill = False
        self.budget = False
        self.assertEqual(self.scheduler().tick(), [])
        self.assertEqual(self.calls, [])
        self.budget = True
        self.assertEqual(len(self.scheduler().tick()), 1)

    def test_a_tool_that_became_unsafe_is_refused_at_run_time(self):
        self.approved(steps=(("kb_index", {}),))
        sched = RoutineScheduler(self.store, self.run_step, clock=lambda: self.now,
                                 spec_of=lambda name: ToolSpec(name, "", {}, "high"))
        self.assertEqual(sched.tick()[0].status, "failed")
        self.assertEqual(self.calls, [])

    def test_report_text_never_contains_step_arguments_or_output(self):
        self.results["kb_index"] = "GEMINI_API_KEY=AIzaSyA1234567890abcdefghijklmnop"
        self.approved(steps=(("kb_index", {"project": "gizli-proje"}),))
        text = self.scheduler().tick()[0].text()
        self.assertNotIn("gizli-proje", text)
        self.assertNotIn("AIzaSy", text)


class ApiTests(Base):
    def test_hud_and_tools(self):
        from hud.viewmodel import HudViewModel
        from tools import routine_tools

        vm = HudViewModel.__new__(HudViewModel)
        vm.runtime = SimpleNamespace(registry=SimpleNamespace(get=SPECS.get))
        from unittest.mock import patch
        with patch.object(routine_tools, "_store", lambda: self.store), \
                patch.object(routine_tools, "_spec_of", SPECS.get), \
                patch("core.routines.shared_store", lambda: self.store):
            text = routine_tools.routine_propose({"name": "gece", "steps": [{"tool": "sys_info"}],
                                                  "every_minutes": 60})
            self.assertIn("onay bekliyor", text)
            self.assertIn("gece", routine_tools.routine_list({}))
            self.assertTrue(vm.routines()[0]["state"] == "pending")
            rid = vm.routines()[0]["id"]
            self.assertTrue(vm.routine_approve(rid))
            self.assertEqual(vm.routines()[0]["state"], "approved")
            self.assertTrue(vm.routine_disable(rid))
            self.assertTrue(vm.routine_delete(rid))
        self.assertTrue(all(t.risk != "high" for t in routine_tools.TOOLS))
        self.assertFalse([t for t in routine_tools.TOOLS if "approve" in t.name])


if __name__ == "__main__":
    unittest.main()
