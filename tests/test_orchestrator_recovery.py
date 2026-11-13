"""Phase 3: orchestrated goals - lifecycle, cancellation, safe restart recovery."""

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.events import EventBus
from core.jobs import JobRunner, JobStore
from core.lifecycle import TaskState, state_of_job
from core.orchestrator import Orchestrator
from core.planner import Plan, Step


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class FixedPlanner:
    def __init__(self, plan):
        self._plan = plan
        self.calls = 0

    def plan(self, goal, context=""):
        self.calls += 1
        return self._plan

    def replan(self, *_a):
        raise AssertionError("replan not expected")


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = JobStore(Path(self.dir.name) / "j.db")
        self.bus = EventBus()
        self.runner = JobRunner(self.store, self.bus)
        self.addCleanup(self.store.close)
        self.addCleanup(self.runner.shutdown)
        self.calls = []
        self.planner = FixedPlanner(Plan("g", [Step("sys_info", {"query": "1"}),
                                               Step("sys_info", {"query": "2"})]))
        self.run_tool = lambda tool, args: self.calls.append(args["query"]) or "ok " + args["query"]
        self.idempotent = lambda tool: tool == "sys_info"

    def orchestrator(self, **kw):
        return Orchestrator(
            self.runner, lambda _id: self.planner, lambda t, a: self.run_tool(t, a),
            is_idempotent=lambda t: self.idempotent(t), bus=self.bus, **kw)

    def job(self, job_id) -> dict:
        return self.store.get(job_id) or {}

    def checkpoint(self, job_id):
        return json.loads(self.job(job_id)["checkpoint"] or "{}")


class RunTests(Base):
    def test_multi_step_goal_completes_with_history(self):
        orch = self.orchestrator()
        job_id = orch.submit_goal("iki adım")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.calls, ["1", "2"])
        data = self.checkpoint(job_id)
        self.assertEqual(data["phase"], "COMPLETED")
        self.assertEqual(sorted(data["done"]), ["s1", "s2"])
        self.assertEqual((orch.status(job_id) or {})["state"], "COMPLETED")
        self.assertEqual([h["id"] for h in orch.history()], [job_id])

    def test_phases_are_visible_while_running(self):
        gate = threading.Event()
        phases = []

        def slow(tool, args):
            phases.append(self.checkpoint(job_id)["phase"])
            gate.wait(3)
            return "ok"

        self.run_tool = slow
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: phases))
        self.assertEqual(phases[0], "RUNNING")
        self.assertIs(state_of_job(self.job(job_id)), TaskState.RUNNING)
        gate.set()
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))

    def test_failed_step_marks_job_failed(self):
        self.run_tool = lambda t, a: "Hata: kalıcı sorun"
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "failed"))
        self.assertEqual((orch.status(job_id) or {})["state"], "FAILED")

    def test_plan_failure_marks_job_failed(self):
        class Broken:
            def plan(self, *_a):
                raise ValueError("plan yok")

        self.planner = Broken()
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "failed"))

    def test_cancel_mid_run_cannot_complete_later(self):
        started, release = threading.Event(), threading.Event()

        def run_tool(tool, args):
            self.calls.append(args["query"])
            started.set()
            release.wait(3)
            return "late result"

        self.run_tool = run_tool
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(started.wait(3))
        self.assertTrue(orch.cancel(job_id))
        release.set()
        time.sleep(0.3)
        self.assertEqual(self.job(job_id)["status"], "cancelled")
        self.assertEqual(self.calls, ["1"], "iptal sonrası ikinci adım başlamamalı")
        self.assertEqual((orch.status(job_id) or {})["state"], "CANCELLED")

    def test_parallel_goals_run_independently(self):
        barrier = threading.Barrier(2, timeout=3)

        def run_tool(tool, args):
            barrier.wait()
            return "ok"

        self.planner = FixedPlanner(Plan("g", [Step("sys_info", {"query": "x"})]))
        self.run_tool = run_tool
        orch = self.orchestrator()
        a, b = orch.submit_goal("a"), orch.submit_goal("b")
        self.assertTrue(wait_for(lambda: self.job(a)["status"] == "completed"
                                 and self.job(b)["status"] == "completed"))


class ReplanAndResourceTests(Base):
    def test_replanned_plan_is_checkpointed_and_phase_returns_to_running(self):
        outputs = iter(["Hata: geçersiz parametre", "ok fixed"])
        self.run_tool = lambda t, a: next(outputs)

        class Revising:
            calls = 0

            def plan(self, goal, context=""):
                return Plan("g", [Step("sys_info", {"query": "bad"})])

            def replan(self, *_a):
                return Plan("g", [Step("sys_info", {"query": "fixed"})])

        self.planner = Revising()
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        data = self.checkpoint(job_id)
        self.assertEqual(data["replans"], 1)
        self.assertEqual([s["id"] for s in data["plan"]], ["r1_s1"])
        self.assertEqual(data["phase"], "COMPLETED")

    def test_approval_step_marks_waiting_approval_phase(self):
        seen = []
        self.planner = FixedPlanner(Plan("g", [
            Step("open_app", {"query": "x"}, needs_approval=True)]))

        def run_tool(tool, args):
            seen.append(self.checkpoint(job_id)["phase"])
            return "ok"

        self.run_tool = run_tool
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(seen, ["WAITING_APPROVAL"])

    def test_adobe_tools_share_one_resource_class(self):
        from core.runtime import resource_for_tool
        self.assertEqual(resource_for_tool("premiere_export"), "adobe")
        self.assertEqual(resource_for_tool("Photoshop_open"), "adobe")
        self.assertEqual(resource_for_tool("sys_info"), "default")


class RecoveryTests(Base):
    def interrupted_job(self, *, done, inflight, tool="sys_info"):
        orch = self.orchestrator()
        steps = [
            {"id": "s1", "tool": tool, "args": {"query": "1"}, "depends_on": [],
             "expect": "", "resource": "default", "needs_approval": False},
            {"id": "s2", "tool": tool, "args": {"query": "2"}, "depends_on": ["s1"],
             "expect": "", "resource": "default", "needs_approval": False},
        ]
        job_id = self.store.create("goal", "kesilen iş", {}, 5, "default")
        self.store.update_progress(job_id, checkpoint={
            "phase": "RUNNING", "plan": steps, "done": done, "inflight": inflight,
            "replans": 0})
        self.store.mark_interrupted()
        return orch, job_id

    def test_resume_runs_only_the_unfinished_steps_without_replanning(self):
        orch, job_id = self.interrupted_job(done={"s1": "ok 1"}, inflight=[])
        self.assertEqual([j["id"] for j in orch.recoverable()], [job_id])
        self.assertTrue(orch.resume(job_id))
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.calls, ["2"])
        self.assertEqual(self.planner.calls, 0, "kurtarmada yeniden planlama yok")
        self.assertEqual(sorted(self.checkpoint(job_id)["done"]), ["s1", "s2"])

    def test_inflight_idempotent_step_is_rerun(self):
        orch, job_id = self.interrupted_job(done={"s1": "ok 1"}, inflight=["s2"])
        orch.resume(job_id)
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.calls, ["2"])

    def test_inflight_side_effect_step_is_never_rerun_automatically(self):
        self.idempotent = lambda tool: False
        orch, job_id = self.interrupted_job(done={}, inflight=["s1"], tool="open_app")
        orch.resume(job_id)
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "failed"))
        self.assertEqual(self.calls, [])
        self.assertIn("yarıda", self.job(job_id)["error"])

    def test_resume_is_refused_for_jobs_that_are_not_interrupted(self):
        orch = self.orchestrator()
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertFalse(orch.resume(job_id))
        self.assertEqual(self.calls, ["1", "2"], "tamamlanan iş tekrar çalışmamalı")

    def test_double_resume_runs_the_job_once(self):
        orch, job_id = self.interrupted_job(done={"s1": "ok 1"}, inflight=[])
        self.assertTrue(orch.resume(job_id))
        self.assertFalse(orch.resume(job_id))
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.calls, ["2"])

    def test_corrupt_checkpoint_falls_back_to_fresh_planning(self):
        orch = self.orchestrator()
        job_id = self.store.create("goal", "g", {}, 5, "default")
        self.store.update_progress(job_id, checkpoint={"plan": "garbage", "done": 5})
        self.store.mark_interrupted()
        orch.resume(job_id)
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.planner.calls, 1)


if __name__ == "__main__":
    unittest.main()
