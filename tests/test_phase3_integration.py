"""Phase 3 remainder: pause/resume, persistent tool history, gateway end-to-end,
multi-task scheduling. Mock tools only; no network, audio or API."""

import asyncio
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.agent_core import AgentCore
from core.events import EventBus
from core.jobs import JobRunner, JobStore
from core.orchestrator import Orchestrator
from core.planner import Plan, Step
from core.task_history import TaskHistory
from core.task_manager import TaskManager
from core.tool_gateway import ToolGatewayError
from core.tool_registry import ToolRegistry
from tests.test_orchestrator_recovery import FixedPlanner, wait_for


def make_registry():
    text = {"type": "STRING"}
    obj = {"type": "OBJECT", "properties": {"query": text}}
    decls = [
        {"name": "sys_info", "description": "x", "parameters": obj},      # read
        {"name": "open_app", "description": "x", "parameters": obj},      # write
        {"name": "delete_file", "description": "x", "parameters": obj},   # confirm (delete_)
    ]
    return ToolRegistry.from_declarations(decls)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = Path(self.dir.name) / "j.db"
        self.store = JobStore(self.db)
        self.bus = EventBus()
        self.runner = JobRunner(self.store, self.bus, {"default": 2})
        self.addCleanup(self.store.close)
        self.addCleanup(self.runner.shutdown)
        self.calls = []

    def orchestrator(self, run_tool, planner, **kw):
        return Orchestrator(self.runner, lambda _i: planner, run_tool,
                            is_idempotent=lambda t: t == "sys_info", bus=self.bus, **kw)

    def job(self, job_id) -> dict:
        return self.store.get(job_id) or {}


class PauseResumeTests(Base):
    def two_step(self, gate):
        def run_tool(tool, args):
            self.calls.append(args["query"])
            if args["query"] == "1":
                gate.wait(3)
            return "ok"

        plan = Plan("g", [Step("sys_info", {"query": "1"}), Step("sys_info", {"query": "2"})])
        return self.orchestrator(run_tool, FixedPlanner(plan))

    def test_pause_holds_the_next_step_until_resumed(self):
        gate = threading.Event()
        orch = self.two_step(gate)
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.calls == ["1"]))
        self.assertTrue(orch.pause(job_id))
        gate.set()
        time.sleep(0.4)
        self.assertEqual(self.calls, ["1"], "duraklatılmışken sonraki adım başlamamalı")
        self.assertEqual(self.job(job_id)["status"], "running")
        self.assertTrue((orch.status(job_id) or {})["paused"])
        self.assertTrue(orch.resume(job_id))
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.calls, ["1", "2"])
        self.assertFalse((orch.status(job_id) or {})["paused"])

    def test_cancel_wins_over_a_paused_job(self):
        gate = threading.Event()
        orch = self.two_step(gate)
        job_id = orch.submit_goal("g")
        wait_for(lambda: self.calls == ["1"])
        orch.pause(job_id)
        gate.set()
        time.sleep(0.2)
        self.assertTrue(orch.cancel(job_id))
        time.sleep(0.4)
        self.assertEqual(self.job(job_id)["status"], "cancelled")
        self.assertEqual(self.calls, ["1"])

    def test_pause_and_resume_are_refused_for_unknown_or_finished_jobs(self):
        orch = self.two_step(threading.Event())
        self.assertFalse(orch.pause("nope"))
        self.assertFalse(orch.resume("nope"))
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.calls == ["1"]))
        orch.cancel(job_id)
        time.sleep(0.2)
        self.assertFalse(orch.pause(job_id))

    def test_double_pause_and_double_resume_are_harmless(self):
        gate = threading.Event()
        orch = self.two_step(gate)
        job_id = orch.submit_goal("g")
        wait_for(lambda: self.calls == ["1"])
        self.assertTrue(orch.pause(job_id))
        self.assertTrue(orch.pause(job_id))
        gate.set()
        self.assertTrue(orch.resume(job_id))
        self.assertFalse(orch.resume(job_id), "çalışan iş ikinci kez devam ettirilmez")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.calls, ["1", "2"])


class TaskHistoryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "h.db"

    def test_finished_and_cancelled_tasks_are_persisted_with_redacted_args(self):
        history = TaskHistory(self.path)
        manager = TaskManager(history=history)
        ok = manager.start("sys_info", {"query": "x", "api_key": "AIzaSECRET123456789"})
        manager.finish(ok)
        bad = manager.start("open_app", {"app_name": "y"})
        manager.finish(bad, status="failed", error="Hata: boom")
        stopped = manager.start("open_app", {"app_name": "z"})
        manager.cancel(stopped, "Acil durdurma")
        running = manager.start("sys_info", {"query": "still"})
        rows = {r["task_id"]: r for r in history.recent()}
        self.assertEqual(rows[ok]["status"], "completed")
        self.assertEqual(rows[bad]["status"], "failed")
        self.assertEqual(rows[stopped]["status"], "cancelled")
        self.assertNotIn(running, rows, "bitmeyen kayıt geçmişe yazılmaz")
        self.assertNotIn("AIzaSECRET", json.dumps(list(rows.values())))
        history.close()

    def test_history_survives_a_restart(self):
        first = TaskHistory(self.path)
        manager = TaskManager(history=first)
        task_id = manager.start("sys_info", {"query": "x"})
        manager.finish(task_id)
        first.close()
        second = TaskHistory(self.path)
        self.assertEqual([r["task_id"] for r in second.recent()], [task_id])
        second.close()

    def test_late_finish_after_cancel_is_not_recorded_twice(self):
        history = TaskHistory(self.path)
        manager = TaskManager(history=history)
        task_id = manager.start("sys_info", {})
        manager.cancel(task_id, "stop")
        manager.finish(task_id)
        rows = [r for r in history.recent() if r["task_id"] == task_id]
        self.assertEqual([r["status"] for r in rows], ["cancelled"])
        history.close()

    def test_a_broken_history_never_breaks_the_task_ledger(self):
        history = TaskHistory(self.path)
        history.close()  # every write now fails
        manager = TaskManager(history=history)
        task_id = manager.start("sys_info", {})
        self.assertTrue(manager.finish(task_id))
        record = manager.get(task_id)
        self.assertEqual(getattr(record, "status", None), "completed")

    def test_retention_is_bounded(self):
        history = TaskHistory(self.path, max_rows=20)
        manager = TaskManager(history=history)
        for _ in range(60):
            manager.finish(manager.start("sys_info", {}))
        self.assertLessEqual(len(history.recent(limit=1000)), 20)
        history.close()

    def test_recent_filters_by_status_and_tool(self):
        history = TaskHistory(self.path)
        manager = TaskManager(history=history)
        manager.finish(manager.start("sys_info", {}))
        manager.finish(manager.start("open_app", {}), status="failed", error="x")
        self.assertEqual(len(history.recent(status="failed")), 1)
        self.assertEqual(len(history.recent(tool="sys_info")), 1)
        history.close()


class GatewayEndToEnd(Base):
    """Orchestrated plan -> ToolGateway (policy, approval, ledger) -> tool."""

    def setUp(self):
        super().setUp()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_loop)
        self.approvals = []
        self.approve = True
        self.executed = []

        async def requester(req):
            self.approvals.append(req.tool)
            return self.approve

        self.core = AgentCore(make_registry(), threading.Event(), approval_requester=requester)

    def stop_loop(self):
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(3)
        self.loop.close()

    def run_tool(self, tool, args):
        async def go():
            try:
                admission = await self.core.admit_tool(tool, args)
            except ToolGatewayError as exc:
                return f"Hata: {exc}"
            self.executed.append(tool)
            self.core.finish_tool(admission.task_id, "ok")
            return "ok"

        return asyncio.run_coroutine_threadsafe(go(), self.loop).result(5)

    def submit(self, *steps):
        planner = FixedPlanner(Plan("g", list(steps)))
        orch = self.orchestrator(self.run_tool, planner)
        return orch, orch.submit_goal("g")

    def test_read_and_write_steps_run_without_a_prompt(self):
        _orch, job_id = self.submit(Step("sys_info", {"query": "x"}),
                                    Step("open_app", {"query": "y"}))
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.approvals, [])
        statuses = [r["status"] for r in self.core.task_manager.snapshot()]
        self.assertEqual(statuses, ["completed", "completed"])

    def test_a_destructive_step_asks_for_approval_and_runs_once_approved(self):
        _orch, job_id = self.submit(Step("delete_file", {"query": "a"}, needs_approval=True))
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.approvals, ["delete_file"])
        self.assertEqual(self.executed, ["delete_file"])

    def test_denied_approval_stops_the_goal_without_retry_or_replan(self):
        self.approve = False
        planner = FixedPlanner(Plan("g", [Step("delete_file", {"query": "a"}),
                                          Step("sys_info", {"query": "after"})]))
        orch = self.orchestrator(self.run_tool, planner)
        job_id = orch.submit_goal("g")
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "failed"))
        self.assertEqual(self.approvals, ["delete_file"], "tek istek; tekrar sorulmaz")
        self.assertEqual(self.executed, [])
        self.assertIn("başarısız", self.job(job_id)["error"])

    def test_the_planner_cannot_bypass_approval_by_flagging_a_step_safe(self):
        _orch, job_id = self.submit(Step("delete_file", {"query": "a"}, needs_approval=False))
        self.assertTrue(wait_for(lambda: self.job(job_id)["status"] == "completed"))
        self.assertEqual(self.approvals, ["delete_file"], "onayı geçit belirler, plan değil")

    def test_emergency_stop_cancels_a_goal_waiting_for_approval(self):
        gate = threading.Event()

        async def slow_requester(req):
            self.approvals.append(req.tool)
            await asyncio.get_running_loop().run_in_executor(None, gate.wait, 3)
            return True

        self.core.broker.requester = slow_requester
        orch, job_id = self.submit(Step("delete_file", {"query": "a"}))
        self.assertTrue(wait_for(lambda: self.approvals == ["delete_file"]))
        self.core.cancel_running_tools("Emergency Stop")
        self.runner.cancel_all("Emergency Stop")
        gate.set()
        time.sleep(0.4)
        self.assertEqual(self.job(job_id)["status"], "cancelled")
        self.assertEqual(self.executed, [], "iptal edilen onaylı işlem çalışmamalı")
        self.assertEqual((orch.status(job_id) or {})["state"], "CANCELLED")

    def test_shutdown_rejects_new_tool_calls(self):
        self.core.gateway.shutdown_event.set()
        _orch, job_id = self.submit(Step("sys_info", {"query": "x"}))
        # Rare full-suite flake (not reproducible alone, 0/42 runs): on failure
        # show the real job record instead of a bare "False is not true".
        reached = wait_for(lambda: self.job(job_id)["status"] == "failed", 10.0)
        self.assertTrue(reached, f"job did not fail in time: {self.job(job_id)}")
        self.assertEqual(self.executed, [])


class MultiTaskTests(Base):
    def test_priority_decides_order_when_the_pool_is_full(self):
        runner = JobRunner(self.store, self.bus, {"default": 1})
        self.addCleanup(runner.shutdown)
        order, gate = [], threading.Event()

        def run_tool(tool, args):
            order.append(args["query"])
            if args["query"] == "block":
                gate.wait(3)
            return "ok"

        class Planner1:
            def plan(self, goal, context=""):
                return Plan(goal, [Step("sys_info", {"query": goal})])

            def replan(self, *_a):
                raise AssertionError

        orch = Orchestrator(runner, lambda _i: Planner1(), run_tool, bus=self.bus)
        first = orch.submit_goal("block", priority=5)
        wait_for(lambda: order == ["block"])
        low = orch.submit_goal("low", priority=9)
        high = orch.submit_goal("high", priority=1)
        gate.set()
        self.assertTrue(wait_for(lambda: all(
            (self.store.get(j) or {}).get("status") == "completed" for j in (first, low, high))))
        self.assertEqual(order, ["block", "high", "low"])

    def test_concurrency_limit_is_respected(self):
        runner = JobRunner(self.store, self.bus, {"default": 2})
        self.addCleanup(runner.shutdown)
        lock, state = threading.Lock(), {"now": 0, "peak": 0}

        def run_tool(tool, args):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.1)
            with lock:
                state["now"] -= 1
            return "ok"

        class Planner1:
            def plan(self, goal, context=""):
                return Plan(goal, [Step("sys_info", {"query": goal})])

            def replan(self, *_a):
                raise AssertionError

        orch = Orchestrator(runner, lambda _i: Planner1(), run_tool, bus=self.bus)
        ids = [orch.submit_goal(f"g{i}") for i in range(6)]
        self.assertTrue(wait_for(lambda: all(
            (self.store.get(j) or {}).get("status") == "completed" for j in ids), 10))
        self.assertEqual(state["peak"], 2)

    def test_stats_summarises_active_and_paused_goals(self):
        gate = threading.Event()

        def run_tool(tool, args):
            gate.wait(3)
            return "ok"

        plan = Plan("g", [Step("sys_info", {"query": "1"}), Step("sys_info", {"query": "2"})])
        orch = self.orchestrator(run_tool, FixedPlanner(plan))
        a, b = orch.submit_goal("a"), orch.submit_goal("b")
        wait_for(lambda: orch.stats()["running"] == 2)
        orch.pause(a)
        stats = orch.stats()
        self.assertEqual((stats["running"], stats["paused"]), (2, 1))
        gate.set()
        orch.resume(a)
        self.assertTrue(wait_for(lambda: orch.stats()["running"] == 0))
        self.assertEqual(orch.stats()["completed"], 2)
        self.assertEqual(b, b)


if __name__ == "__main__":
    unittest.main()
