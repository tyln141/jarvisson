"""Phase 2B: Emergency Stop and shutdown lifecycle, fully mocked.

No real Gemini, microphone, speaker, OAuth or network. The Live client, session and
audio layer are fakes; ``ui`` is a MagicMock.
"""

import asyncio
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.approvals import ApprovalRequest
from tests.test_live_support import until


class RecordingSession:
    def __init__(self):
        self.sent = []
        self.closed = False

    async def receive(self):
        await asyncio.sleep(3600)
        yield  # pragma: no cover

    async def send_realtime_input(self, **kwargs):
        self.sent.append(kwargs)

    async def send_client_content(self, **kwargs):
        self.sent.append(kwargs)

    async def send_tool_response(self, **kwargs):
        self.sent.append(kwargs)


class Connect:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        self.session.closed = True
        return False


class ScriptedLive:
    def __init__(self, script):
        self.script, self.calls, self.sessions = list(script), 0, []

    def connect(self, **_kw):
        self.calls += 1
        step = self.script.pop(0) if self.script else RecordingSession()
        if isinstance(step, Exception):
            raise step
        self.sessions.append(step)
        return Connect(step)


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import main
        self.main = main
        self.data = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"JARVIS_DATA_DIR": self.data.name})
        self.env.start()
        self.ui = MagicMock()
        self.ui.on_shutdown = None
        self.ui.muted = False
        self.jl = main.JarvisLive(self.ui)
        self.pya = MagicMock()

        async def idle(*_a, **_k):
            await asyncio.sleep(3600)

        self.patches = [
            patch.object(self.jl, "_send_realtime", idle),
            patch.object(self.jl, "_listen_audio", idle),
            patch.object(self.jl, "_play_audio", idle),
            patch.object(main, "get_api_key", lambda: "fake-key-for-tests"),
            patch.object(main, "pya", self.pya),
            patch.object(main, "delay_for", lambda _kind, _backoff: 0.01),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        self.jl.runtime.close()  # idempotent; run() may already have closed it
        await asyncio.sleep(0.05)
        self.data.cleanup()

    def logs(self):
        return " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)

    def attach_engine_state(self):
        """Put the instance in the state run() leaves it in while connected."""
        self.session = RecordingSession()
        self.in_q: asyncio.Queue = asyncio.Queue()
        self.out_q: asyncio.Queue = asyncio.Queue()
        self.jl._loop = asyncio.get_running_loop()
        self.jl._restart_async = asyncio.Event()
        self.jl.session = self.session  # pyright: ignore[reportAttributeAccessIssue]
        self.jl.audio_in_queue = self.in_q
        self.jl.out_queue = self.out_q
        return self.session

    def job_status(self, job_id):
        row = self.jl.runtime.store.get(job_id)
        return row["status"] if row else None

    @staticmethod
    def waiting_job(ctx) -> str:
        ctx.cancel.wait(5)
        return "x"

    def run_with(self, live):
        return patch.object(
            self.main.genai, "Client",
            lambda **_kw: SimpleNamespace(aio=SimpleNamespace(live=live)))


class EmergencyStopTests(Base):
    async def test_stop_cancels_tools_approvals_jobs_and_audio(self):
        session = self.attach_engine_state()
        self.in_q.put_nowait(b"chunk")
        self.out_q.put_nowait({"data": b"mic"})
        self.jl.set_speaking(True)
        gateway = self.jl.agent_core.gateway
        task_id = gateway.task_manager.start("probe", {})
        gate = asyncio.Event()

        async def requester(_req):
            await gate.wait()
            return True

        gateway.broker.requester = requester
        approval = asyncio.ensure_future(gateway.broker.request(
            ApprovalRequest(tool="probe", risk="high", title="t", detail="d")))
        await asyncio.sleep(0.05)
        self.jl.runtime.jobs.register_kind("t", self.waiting_job)
        job = self.jl.runtime.jobs.submit("t", "uzun iş")
        self.assertTrue(await until(
            lambda: self.job_status(job) == "running"))

        self.jl._on_stop_command()

        approved = await asyncio.wait_for(approval, 2)
        self.assertFalse(approved, "bekleyen onay reddedilmeli")
        record = gateway.task_manager.get(task_id)
        self.assertIsNotNone(record)
        self.assertEqual(getattr(record, "status", None), "cancelled")
        self.assertTrue(await until(
            lambda: self.job_status(job) == "cancelled"))
        self.assertTrue(await until(lambda: {"audio_stream_end": True} in session.sent))
        self.assertTrue(self.in_q.empty())
        self.assertTrue(self.out_q.empty())
        self.assertFalse(self.jl._is_speaking)
        restart = self.jl._restart_async
        self.assertTrue(restart is not None and restart.is_set())
        self.assertTrue(self.jl._stop_requested.is_set())

    async def test_repeated_and_concurrent_stops_are_safe(self):
        self.attach_engine_state()
        task_id = self.jl.agent_core.gateway.task_manager.start("probe", {})
        errors = []

        def hammer():
            try:
                for _ in range(5):
                    self.jl._on_stop_command()
            except Exception as exc:  # pragma: no cover - failure path
                errors.append(exc)

        threads = [threading.Thread(target=hammer) for _ in range(4)]
        for t in threads:
            t.start()
        await asyncio.to_thread(lambda: [t.join(5) for t in threads])
        await asyncio.sleep(0.1)
        self.assertEqual(errors, [])
        record = self.jl.agent_core.gateway.task_manager.get(task_id)
        self.assertEqual(getattr(record, "status", None), "cancelled")
        self.assertTrue(self.jl._stop_requested.is_set())

    async def test_one_failing_step_does_not_skip_the_rest(self):
        session = self.attach_engine_state()
        self.jl.runtime.jobs.register_kind("t", self.waiting_job)
        job = self.jl.runtime.jobs.submit("t", "uzun iş")
        await until(lambda: self.job_status(job) == "running")

        def boom(_reason="x"):
            raise RuntimeError("gateway exploded")

        with patch.object(self.jl.agent_core, "cancel_running_tools", boom):
            self.jl._on_stop_command()

        self.assertTrue(self.jl._stop_requested.is_set())
        self.assertTrue(await until(
            lambda: self.job_status(job) == "cancelled"))
        self.assertTrue(await until(lambda: {"audio_stream_end": True} in session.sent))
        self.assertIn("Emergency Stop", self.logs())

    async def test_stop_before_the_engine_runs_does_not_mute_the_next_session(self):
        self.jl._on_stop_command()  # no loop yet: nothing can consume the flag
        live = ScriptedLive([RecordingSession()])
        seen = []
        orig = self.jl._flush_pending_text

        async def spy():
            seen.append(self.jl._stop_requested.is_set())
            await orig()

        with self.run_with(live), patch.object(self.jl, "_flush_pending_text", spy):
            task = asyncio.ensure_future(self.jl.run())
            self.assertTrue(await until(lambda: seen))
            self.jl._shutdown_requested.set()
            await asyncio.wait_for(task, 10)
        self.assertEqual(seen, [False], "bağlanan oturum susturulmuş kalmamalı")

    async def test_cancelled_task_cannot_complete_afterwards(self):
        gateway = self.jl.agent_core.gateway
        task_id = gateway.task_manager.start("probe", {})
        self.jl._on_stop_command()
        self.jl.agent_core.finish_tool(task_id, "late result")
        record = gateway.task_manager.get(task_id)
        self.assertEqual(getattr(record, "status", None), "cancelled")

    async def test_stop_restarts_the_live_session_and_closes_the_old_one(self):
        live = ScriptedLive([RecordingSession(), RecordingSession()])
        with self.run_with(live):
            task = asyncio.ensure_future(self.jl.run())
            self.assertTrue(await until(lambda: live.calls == 1 and self.jl.session))
            self.jl._on_stop_command()
            self.assertTrue(await until(lambda: live.calls == 2))
            self.assertTrue(live.sessions[0].closed, "eski oturum kapatılmalı")
            self.assertTrue(await until(lambda: not self.jl._stop_requested.is_set()))
            self.jl._shutdown_requested.set()
            await asyncio.wait_for(task, 10)


class ShutdownTests(Base):
    async def test_normal_shutdown_closes_session_runtime_and_audio(self):
        live = ScriptedLive([RecordingSession()])
        jobs = self.jl.runtime.jobs
        with self.run_with(live):
            task = asyncio.ensure_future(self.jl.run())
            self.assertTrue(await until(lambda: self.jl.session is not None))
            self.jl.request_shutdown()
            await asyncio.wait_for(task, 10)
        self.assertTrue(live.sessions[0].closed)
        self.assertIsNone(self.jl.session)
        self.assertIsNone(self.jl.runtime.loop)
        self.assertTrue(jobs._closed, "iş yöneticisi kapatılmalı")
        self.pya.terminate.assert_called_once()

    async def test_double_shutdown_request_is_harmless(self):
        live = ScriptedLive([RecordingSession()])
        with self.run_with(live):
            task = asyncio.ensure_future(self.jl.run())
            await until(lambda: self.jl.session is not None)
            self.jl.request_shutdown()
            self.jl.request_shutdown()
            await asyncio.wait_for(task, 10)
        self.jl.request_shutdown()  # after the loop is gone
        self.pya.terminate.assert_called_once()

    async def test_unexpected_error_then_shutdown_still_cleans_up(self):
        live = ScriptedLive([RuntimeError("something odd"), RecordingSession()])
        with self.run_with(live):
            task = asyncio.ensure_future(self.jl.run())
            self.assertTrue(await until(lambda: live.calls >= 2))
            self.jl.request_shutdown()
            await asyncio.wait_for(task, 10)
        self.assertIsNone(self.jl.session)
        self.pya.terminate.assert_called_once()

    async def test_stop_and_shutdown_after_a_terminal_error_do_not_raise(self):
        live = ScriptedLive([RuntimeError("1008 None. free tier is not available")])
        with self.run_with(live):
            await asyncio.wait_for(self.jl.run(), 5)  # ends by itself
        self.jl._on_stop_command()
        self.jl._on_stop_command()
        self.jl.request_shutdown()
        self.jl.request_shutdown()

    async def test_runtime_close_twice_does_not_raise(self):
        self.jl.runtime.close()
        self.jl.runtime.close()

    async def test_shutdown_leaves_no_job_worker_running(self):
        started, ended = threading.Event(), threading.Event()

        def long_job(ctx):
            started.set()
            ctx.cancel.wait(30)  # only a shutdown/cancel signal can end this early
            ended.set()
            return "x"

        self.jl.runtime.jobs.register_kind("t", long_job)
        self.jl.runtime.jobs.submit("t", "uzun iş")
        self.assertTrue(await asyncio.to_thread(started.wait, 3))
        live = ScriptedLive([RecordingSession()])
        with self.run_with(live):
            task = asyncio.ensure_future(self.jl.run())
            await until(lambda: self.jl.session is not None)
            self.jl.request_shutdown()
            await asyncio.wait_for(task, 10)
        self.assertTrue(await asyncio.to_thread(ended.wait, 5),
                        "kapanışta iş işçisi sahipsiz kalmamalı")


class EngineThreadTests(unittest.TestCase):
    def test_run_engine_survives_an_unexpected_exception(self):
        import main
        ui = MagicMock()

        class Broken:
            async def run(self):
                raise RuntimeError("secret-detail-should-not-leak")

        main._run_engine(ui, Broken())  # must not raise
        logs = " ".join(str(c.args[0]) for c in ui.write_log.call_args_list)
        self.assertIn("beklenmedik", logs)
        self.assertNotIn("secret-detail-should-not-leak", logs)
        ui.set_state.assert_any_call("ERROR")

    def test_run_engine_handles_keyboard_interrupt(self):
        import main

        class Interrupted:
            async def run(self):
                raise KeyboardInterrupt

        main._run_engine(MagicMock(), Interrupted())

    def test_wait_for_engine_joins_a_finishing_thread_and_never_hangs(self):
        import main
        quick = threading.Thread(target=lambda: None)
        quick.start()
        self.assertTrue(main._wait_for_engine(quick, 2.0))
        release = threading.Event()
        stuck = threading.Thread(target=release.wait, daemon=True)
        stuck.start()
        self.assertFalse(main._wait_for_engine(stuck, 0.1))
        release.set()
        stuck.join(2)
        self.assertTrue(main._wait_for_engine(None, 0.1))


if __name__ == "__main__":
    unittest.main()
