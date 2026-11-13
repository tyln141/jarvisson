"""Phase 3: dependency-aware plans and the parallel/serial executor."""

import json
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.executor import Executor
from core.planner import Plan, PlanError, Planner, Step
from tests.test_planner_executor import llm_returning, registry


def plan_of(*steps):
    return Plan("g", list(steps))


class PlanStructureTests(unittest.TestCase):
    def test_default_is_a_sequential_chain_with_auto_ids(self):
        plan = plan_of(Step("sys_info"), Step("sys_info"), Step("sys_info"))
        self.assertEqual([s.id for s in plan.steps], ["s1", "s2", "s3"])
        self.assertEqual([s.depends_on for s in plan.steps], [[], ["s1"], ["s2"]])

    def test_explicit_empty_depends_means_independent(self):
        plan = plan_of(Step("sys_info", depends_on=[]), Step("sys_info", depends_on=[]))
        self.assertEqual([s.depends_on for s in plan.steps], [[], []])
        self.assertEqual([s.id for s in plan.ready(set(), set())], ["s1", "s2"])

    def test_ready_respects_dependencies_and_started(self):
        plan = plan_of(Step("sys_info", id="a", depends_on=[]),
                       Step("sys_info", id="b", depends_on=["a"]),
                       Step("sys_info", id="c", depends_on=["a", "b"]))
        self.assertEqual([s.id for s in plan.ready(set(), set())], ["a"])
        self.assertEqual([s.id for s in plan.ready({"a"}, {"a"})], ["b"])
        self.assertEqual([s.id for s in plan.ready({"a"}, {"a", "b"})], [])
        self.assertEqual([s.id for s in plan.ready({"a", "b"}, {"a", "b"})], ["c"])

    def test_invalid_graphs_are_rejected(self):
        bad = {
            "unknown dep": [Step("sys_info", id="a", depends_on=["zzz"])],
            "duplicate id": [Step("sys_info", id="a", depends_on=[]),
                             Step("sys_info", id="a", depends_on=[])],
            "self dep": [Step("sys_info", id="a", depends_on=["a"])],
            "cycle": [Step("sys_info", id="a", depends_on=["b"]),
                      Step("sys_info", id="b", depends_on=["a"])],
        }
        for name, steps in bad.items():
            with self.subTest(name), self.assertRaises(PlanError):
                plan_of(*steps)

    def test_requires_approval_flag(self):
        plan = plan_of(Step("sys_info"), Step("open_app", needs_approval=True))
        self.assertTrue(plan.requires_approval)
        self.assertFalse(plan_of(Step("sys_info")).requires_approval)


class PlannerGraphTests(unittest.TestCase):
    def test_planner_reads_ids_and_depends(self):
        raw = json.dumps({"steps": [
            {"id": "a", "tool": "sys_info", "args": {"query": "1"}, "depends_on": []},
            {"id": "b", "tool": "sys_info", "args": {"query": "2"}, "depends_on": []},
            {"id": "c", "tool": "open_app", "args": {"app_name": "x"},
             "depends_on": ["a", "b"]}]})
        plan = Planner(registry(), llm_returning(raw)).plan("g")
        self.assertEqual([s.depends_on for s in plan.steps], [[], [], ["a", "b"]])

    def test_planner_rejects_bad_graph(self):
        raw = json.dumps({"steps": [
            {"id": "a", "tool": "sys_info", "args": {"query": "1"}, "depends_on": ["a"]}]})
        with self.assertRaises(PlanError):
            Planner(registry(), llm_returning(raw)).plan("g")

    def test_non_list_depends_is_rejected(self):
        raw = json.dumps({"steps": [
            {"tool": "sys_info", "args": {"query": "1"}, "depends_on": "s9"}]})
        with self.assertRaises(PlanError):
            Planner(registry(), llm_returning(raw)).plan("g")

    def test_approval_and_resource_annotations(self):
        raw = json.dumps({"steps": [
            {"tool": "sys_info", "args": {"query": "1"}},
            {"tool": "open_app", "args": {"app_name": "x"}}]})
        planner = Planner(
            registry(), llm_returning(raw),
            approval_check=lambda tool, _a: tool == "open_app",
            resource_of=lambda tool: "adobe" if tool == "open_app" else "default")
        plan = planner.plan("g")
        self.assertEqual([s.needs_approval for s in plan.steps], [False, True])
        self.assertEqual([s.resource for s in plan.steps], ["default", "adobe"])
        self.assertTrue(plan.requires_approval)

    def test_failing_annotation_hooks_do_not_break_planning(self):
        def boom(*_a):
            raise RuntimeError("x")

        raw = json.dumps({"steps": [{"tool": "sys_info", "args": {"query": "1"}}]})
        plan = Planner(registry(), llm_returning(raw), approval_check=boom,
                       resource_of=boom).plan("g")
        self.assertTrue(plan.steps[0].needs_approval, "bilinmiyorsa onay varsay")


class Tracker:
    """Records concurrency so tests can prove overlap or its absence."""

    def __init__(self, delay=0.05):
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.order = []
        self.delay = delay

    def __call__(self, tool, args):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.order.append(("start", args.get("query") or args.get("app_name")))
        time.sleep(self.delay)
        with self.lock:
            self.active -= 1
            self.order.append(("end", args.get("query") or args.get("app_name")))
        return f"ok {args}"


class ExecutorDagTests(unittest.TestCase):
    def test_independent_steps_really_run_in_parallel(self):
        barrier = threading.Barrier(2, timeout=3)

        def run_tool(_tool, _args):
            barrier.wait()  # deadlocks (BrokenBarrierError) if run serially
            return "ok"

        plan = plan_of(Step("sys_info", {"query": "1"}, depends_on=[]),
                       Step("sys_info", {"query": "2"}, depends_on=[]))
        result = Executor(run_tool, max_parallel=2).run(plan)
        self.assertTrue(result.ok, result.summary)

    def test_dependents_wait_for_their_dependencies(self):
        tracker = Tracker()
        plan = plan_of(Step("sys_info", {"query": "a"}, id="a", depends_on=[]),
                       Step("sys_info", {"query": "b"}, id="b", depends_on=["a"]))
        self.assertTrue(Executor(tracker, max_parallel=3).run(plan).ok)
        self.assertEqual(tracker.order, [("start", "a"), ("end", "a"),
                                         ("start", "b"), ("end", "b")])

    def test_default_chain_is_serial_even_with_parallel_enabled(self):
        tracker = Tracker()
        plan = plan_of(*[Step("sys_info", {"query": str(i)}) for i in range(4)])
        self.assertTrue(Executor(tracker, max_parallel=4).run(plan).ok)
        self.assertEqual(tracker.peak, 1)

    def test_parallelism_is_capped(self):
        tracker = Tracker()
        plan = plan_of(*[Step("sys_info", {"query": str(i)}, depends_on=[])
                         for i in range(6)])
        self.assertTrue(Executor(tracker, max_parallel=2).run(plan).ok)
        self.assertEqual(tracker.peak, 2)

    def test_steps_needing_approval_run_alone(self):
        tracker = Tracker()
        plan = plan_of(
            Step("sys_info", {"query": "r1"}, depends_on=[]),
            Step("open_app", {"app_name": "w"}, depends_on=[], needs_approval=True),
            Step("sys_info", {"query": "r2"}, depends_on=[]))
        self.assertTrue(Executor(tracker, max_parallel=3).run(plan).ok)
        starts = [e for e in tracker.order if e[0] == "start"]
        approval_at = tracker.order.index(("start", "w"))
        self.assertEqual(tracker.order[approval_at + 1], ("end", "w"),
                         "onaylı adım tek başına çalışmalı")
        self.assertEqual(len(starts), 3)

    def test_per_resource_limit(self):
        tracker = Tracker()
        plan = plan_of(*[Step("sys_info", {"query": str(i)}, depends_on=[],
                              resource="adobe") for i in range(3)])
        result = Executor(tracker, max_parallel=3,
                          resource_limits={"adobe": 1}).run(plan)
        self.assertTrue(result.ok)
        self.assertEqual(tracker.peak, 1)

    def test_failed_branch_blocks_dependents_but_keeps_independent_results(self):
        def run_tool(_tool, args):
            return "Hata: kalıcı sorun" if args["query"] == "bad" else f"ok {args['query']}"

        plan = plan_of(
            Step("sys_info", {"query": "bad"}, id="bad", depends_on=[]),
            Step("sys_info", {"query": "good"}, id="good", depends_on=[]),
            Step("sys_info", {"query": "after"}, id="after", depends_on=["bad"]))
        result = Executor(run_tool, max_parallel=2).run(plan)
        self.assertFalse(result.ok)
        self.assertEqual(result.step_outputs.get("good"), "ok good")
        self.assertNotIn("after", result.step_outputs)
        self.assertIn("after", result.skipped)

    def test_cancel_during_a_batch_discards_late_results(self):
        stop = threading.Event()
        recorded = []

        def run_tool(_tool, args):
            time.sleep(0.15)
            stop.set()
            return "late result"

        plan = plan_of(Step("sys_info", {"query": "1"}, depends_on=[]),
                       Step("sys_info", {"query": "2"}, depends_on=[]),
                       Step("sys_info", {"query": "3"}, depends_on=["s1"]))
        result = Executor(run_tool, max_parallel=2).run(
            plan, should_stop=stop.is_set,
            on_event=lambda kind, step, out=None: recorded.append(kind))
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "İptal edildi.")
        self.assertNotIn("done", recorded, "iptal sonrası sonuç kaydedilmemeli")
        self.assertEqual(result.step_outputs, {})

    def test_total_step_cap_prevents_endless_work(self):
        def run_tool(_tool, _args):
            return "Hata: geçersiz değer"  # bad_input -> replan, forever

        class Looping:
            def replan(self, goal, done, failed, error):
                return plan_of(Step("sys_info", {"query": "again"}))

        executor = Executor(run_tool, planner=Looping(), max_replans=1000,
                            max_total_steps=5)
        result = executor.run(plan_of(Step("sys_info", {"query": "x"})))
        self.assertFalse(result.ok)
        self.assertIn("üst sınır", result.summary)

    def test_completed_steps_are_not_run_again(self):
        calls = []

        def run_tool(_tool, args):
            calls.append(args["query"])
            return "ok"

        plan = plan_of(Step("sys_info", {"query": "1"}), Step("sys_info", {"query": "2"}))
        result = Executor(run_tool).run(plan, completed={"s1": "previous output"})
        self.assertTrue(result.ok)
        self.assertEqual(calls, ["2"])
        self.assertEqual(result.step_outputs["s1"], "previous output")

    def test_events_report_start_and_done(self):
        events = []
        plan = plan_of(Step("sys_info", {"query": "1"}))
        Executor(lambda t, a: "ok").run(
            plan, on_event=lambda kind, step, out=None: events.append((kind, step.id)))
        self.assertEqual(events, [("start", "s1"), ("done", "s1")])

    def test_replanned_steps_get_unique_ids_and_keep_finished_work(self):
        outputs = iter(["ok first", "Hata: geçersiz parametre", "ok fixed"])
        seen = []

        def run_tool(_tool, args):
            seen.append(args["query"])
            return next(outputs)

        class Revised:
            def replan(self, goal, done, failed, error):
                return plan_of(Step("sys_info", {"query": "fixed"}))

        plan = plan_of(Step("sys_info", {"query": "first"}),
                       Step("sys_info", {"query": "second"}))
        result = Executor(run_tool, planner=Revised()).run(plan)
        self.assertTrue(result.ok, result.summary)
        self.assertEqual(seen, ["first", "second", "fixed"])
        self.assertEqual(result.replans, 1)
        self.assertEqual(len(result.step_outputs), 2)
        self.assertEqual(len(set(result.step_outputs)), 2)


if __name__ == "__main__":
    unittest.main()
