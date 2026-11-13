"""Phase 3: explicit task lifecycle with validated transitions."""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.jobs import JobStore
from core.lifecycle import (
    InvalidTransition, TaskLifecycle, TaskState, is_recoverable, state_of_job)

S = TaskState


class TransitionTests(unittest.TestCase):
    def test_happy_path(self):
        life = TaskLifecycle()
        self.assertIs(life.state, S.PENDING)
        for nxt in (S.PLANNING, S.RUNNING, S.WAITING_APPROVAL, S.RUNNING, S.COMPLETED):
            life.transition(nxt)
        self.assertIs(life.state, S.COMPLETED)
        self.assertTrue(life.terminal)

    def test_replan_goes_back_to_planning(self):
        life = TaskLifecycle(S.RUNNING)
        life.transition(S.PLANNING)
        life.transition(S.RUNNING)

    def test_invalid_transitions_raise(self):
        for start, bad in ((S.PENDING, S.COMPLETED), (S.PENDING, S.WAITING_APPROVAL),
                           (S.PLANNING, S.COMPLETED), (S.WAITING_APPROVAL, S.COMPLETED),
                           (S.COMPLETED, S.RUNNING), (S.FAILED, S.RUNNING),
                           (S.CANCELLED, S.COMPLETED), (S.CANCELLED, S.RUNNING)):
            with self.subTest(start=start, bad=bad), self.assertRaises(InvalidTransition):
                TaskLifecycle(start).transition(bad)

    def test_try_transition_reports_instead_of_raising(self):
        life = TaskLifecycle(S.CANCELLED)
        self.assertFalse(life.try_transition(S.COMPLETED))
        self.assertIs(life.state, S.CANCELLED)

    def test_same_state_is_idempotent_unless_terminal(self):
        life = TaskLifecycle(S.RUNNING)
        life.transition(S.RUNNING)
        done = TaskLifecycle(S.COMPLETED)
        with self.assertRaises(InvalidTransition):
            done.transition(S.COMPLETED)

    def test_cancel_wins_over_a_late_completion_under_threads(self):
        def race(life, target, go, outcomes):
            go.wait()
            outcomes.append(life.try_transition(target))

        for _ in range(50):
            life = TaskLifecycle(S.RUNNING)
            go = threading.Barrier(2)
            outcomes = []
            threads = [threading.Thread(target=race, args=(life, t, go, outcomes))
                       for t in (S.COMPLETED, S.CANCELLED)]
            [t.start() for t in threads]
            [t.join(3) for t in threads]
            self.assertEqual(sum(outcomes), 1, "tam olarak bir geçiş kazanmalı")
            self.assertTrue(life.terminal)

    def test_listener_sees_each_change_and_cannot_break_the_machine(self):
        seen = []
        life = TaskLifecycle(on_change=lambda old, new: seen.append((old, new)))
        life.transition(S.PLANNING)

        def boom(_o, _n):
            raise RuntimeError("listener failed")

        life.on_change = boom
        life.transition(S.RUNNING)
        self.assertEqual(seen, [(S.PENDING, S.PLANNING)])
        self.assertIs(life.state, S.RUNNING)


class JobMappingTests(unittest.TestCase):
    def job(self, status, phase=None):
        checkpoint = json.dumps({"phase": phase}) if phase else "{}"
        return {"status": status, "checkpoint": checkpoint}

    def test_status_mapping(self):
        self.assertIs(state_of_job(self.job("queued")), S.PENDING)
        self.assertIs(state_of_job(self.job("running")), S.RUNNING)
        self.assertIs(state_of_job(self.job("running", "PLANNING")), S.PLANNING)
        self.assertIs(state_of_job(self.job("running", "WAITING_APPROVAL")),
                      S.WAITING_APPROVAL)
        self.assertIs(state_of_job(self.job("completed")), S.COMPLETED)
        self.assertIs(state_of_job(self.job("failed")), S.FAILED)
        self.assertIs(state_of_job(self.job("cancelled")), S.CANCELLED)

    def test_interrupted_is_failed_but_recoverable(self):
        job = self.job("interrupted")
        self.assertIs(state_of_job(job), S.FAILED)
        self.assertTrue(is_recoverable(job))
        self.assertFalse(is_recoverable(self.job("failed")))

    def test_garbage_checkpoint_or_phase_falls_back_safely(self):
        self.assertIs(state_of_job({"status": "running", "checkpoint": "{not json"}),
                      S.RUNNING)
        self.assertIs(state_of_job(self.job("running", "NOPE")), S.RUNNING)
        self.assertIs(state_of_job(self.job("completed", "PLANNING")), S.COMPLETED)


class StoreTransitionTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = JobStore(Path(self.dir.name) / "j.db")
        self.addCleanup(self.store.close)
        self.job = self.store.create("k", "g", {}, 5, "default")

    def test_a_queued_job_cannot_complete_without_running(self):
        self.assertFalse(self.store.set_status(self.job, "completed"))
        self.assertEqual((self.store.get(self.job) or {})["status"], "queued")

    def test_terminal_state_never_changes(self):
        self.assertTrue(self.store.set_status(self.job, "running"))
        self.assertTrue(self.store.set_status(self.job, "cancelled"))
        self.assertFalse(self.store.set_status(self.job, "completed"))
        self.assertEqual((self.store.get(self.job) or {})["status"], "cancelled")

    def test_normal_run_path_still_works(self):
        self.assertTrue(self.store.set_status(self.job, "running"))
        self.assertTrue(self.store.set_status(self.job, "completed", result="ok"))


if __name__ == "__main__":
    unittest.main()
