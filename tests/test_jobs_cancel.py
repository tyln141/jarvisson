import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from actions.proc import run_cancellable
from core.cancel import run_with_cancel
from core.events import EventBus
from core.jobs import JobRunner, JobStore


def wait_for(predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class ProcCancelTests(unittest.TestCase):
    def test_cancel_kills_the_child_process_quickly(self):
        event = threading.Event()
        threading.Timer(0.4, event.set).start()
        started = time.monotonic()
        result = run_cancellable([sys.executable, "-c", "import time; time.sleep(60)"], timeout=60, cancel_event=event)
        self.assertTrue(result.cancelled)
        self.assertLess(time.monotonic() - started, 6)

    def test_timeout_kills_and_reports(self):
        result = run_cancellable([sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.5)
        self.assertTrue(result.timed_out)

    def test_normal_output_is_captured(self):
        result = run_cancellable([sys.executable, "-c", "print('merhaba')"], timeout=20)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "merhaba"))

    def test_ambient_event_is_used_without_passing_it(self):
        event = threading.Event()
        threading.Timer(0.3, event.set).start()
        result = run_with_cancel(event, run_cancellable, [sys.executable, "-c", "import time; time.sleep(60)"], timeout=60)
        self.assertTrue(result.cancelled)


class JobRunnerTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = JobStore(Path(self.dir.name) / "jobs.db")
        self.bus = EventBus()
        self.runner = JobRunner(self.store, self.bus, limits={"default": 2, "adobe": 1})
        self.addCleanup(self.store.close)
        self.addCleanup(lambda: self.runner._pool.shutdown(wait=False, cancel_futures=True))

    def status(self, job_id):
        return self.store.get(job_id)["status"]

    def test_job_completes_and_reports_progress(self):
        events = []
        self.bus.subscribe("job.", lambda t, p: events.append(t))

        def work(ctx):
            ctx.progress("yarı yolda", 0.5)
            return "bitti"

        self.runner.register_kind("t", work)
        job = self.runner.submit("t", "deneme")
        self.assertTrue(wait_for(lambda: self.status(job) == "completed"))
        self.assertEqual(self.store.get(job)["result"], "bitti")
        self.assertIn("job.progress", events)
        self.assertIn("job.finished", events)

    def test_cancelled_running_job_never_becomes_completed(self):
        gate = threading.Event()

        def work(ctx):
            gate.wait(5)
            return "geç bitti"

        self.runner.register_kind("t", work)
        job = self.runner.submit("t", "uzun")
        self.assertTrue(wait_for(lambda: self.status(job) == "running"))
        self.assertTrue(self.runner.cancel(job))
        gate.set()
        time.sleep(0.3)
        self.assertEqual(self.status(job), "cancelled")

    def test_cancel_kills_real_subprocess_inside_job(self):
        def work(ctx):
            res = run_cancellable([sys.executable, "-c", "import time; time.sleep(60)"], timeout=60)
            return "iptal" if res.cancelled else "bitti"

        self.runner.register_kind("t", work)
        job = self.runner.submit("t", "alt süreç")
        self.assertTrue(wait_for(lambda: self.status(job) == "running"))
        time.sleep(0.4)
        started = time.monotonic()
        self.runner.cancel(job)
        self.assertTrue(wait_for(lambda: self.runner._running == {}, 8))
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(self.status(job), "cancelled")

    def test_resource_limit_serializes_adobe_jobs(self):
        active, peak, lock = 0, 0, threading.Lock()

        def work(ctx):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.15)
            with lock:
                active -= 1
            return "ok"

        self.runner.register_kind("t", work)
        jobs = [self.runner.submit("t", f"j{i}", resource="adobe") for i in range(3)]
        self.assertTrue(wait_for(lambda: all(self.status(j) == "completed" for j in jobs)))
        self.assertEqual(peak, 1)

    def test_priority_orders_queued_jobs(self):
        order, gate = [], threading.Event()
        self.runner = JobRunner(self.store, self.bus, limits={"default": 1})
        self.addCleanup(lambda: self.runner._pool.shutdown(wait=False, cancel_futures=True))

        def work(ctx):
            order.append(ctx.goal)
            gate.wait(5)
            return "ok"

        self.runner.register_kind("t", work)
        first = self.runner.submit("t", "ilk")
        self.assertTrue(wait_for(lambda: order == ["ilk"]))
        low = self.runner.submit("t", "düşük", priority=9)
        high = self.runner.submit("t", "yüksek", priority=1)
        gate.set()
        self.assertTrue(wait_for(lambda: self.status(low) == "completed" and self.status(high) == "completed"))
        self.assertEqual(order, ["ilk", "yüksek", "düşük"])

    def test_failure_is_recorded(self):
        def work(ctx):
            raise RuntimeError("patladı")

        self.runner.register_kind("t", work)
        job = self.runner.submit("t", "x")
        self.assertTrue(wait_for(lambda: self.status(job) == "failed"))
        self.assertIn("patladı", self.store.get(job)["error"])

    def test_interrupted_on_restart_and_resumable_with_checkpoint(self):
        gate = threading.Event()

        def work(ctx):
            if not ctx.checkpoint_data:
                ctx.checkpoint({"step": 3})
                gate.wait(5)
            return f"devam:{ctx.checkpoint_data.get('step')}"

        self.runner.register_kind("t", work)
        job = self.runner.submit("t", "uzun")
        self.assertTrue(wait_for(lambda: self.store.get(job)["checkpoint"] != "{}"))
        # simulate app restart: new store handle + new runner
        self.store.mark_interrupted()
        self.assertEqual(self.status(job), "interrupted")
        gate.set()
        runner2 = JobRunner(self.store, self.bus)
        self.addCleanup(lambda: runner2._pool.shutdown(wait=False, cancel_futures=True))
        runner2.register_kind("t", work)
        self.assertTrue(runner2.resume(job))
        self.assertTrue(wait_for(lambda: self.status(job) == "completed"))
        self.assertEqual(self.store.get(job)["result"], "devam:3")

    def test_only_interrupted_jobs_can_resume(self):
        self.runner.register_kind("t", lambda ctx: "ok")
        job = self.runner.submit("t", "x")
        self.assertTrue(wait_for(lambda: self.status(job) == "completed"))
        self.assertFalse(self.runner.resume(job))

    def test_secrets_in_payload_are_redacted(self):
        self.runner.register_kind("t", lambda ctx: "ok")
        job = self.runner.submit("t", "x", {"api_key": "SUPERSECRET"})
        self.assertNotIn("SUPERSECRET", self.store.get(job)["payload"])


if __name__ == "__main__":
    unittest.main()
