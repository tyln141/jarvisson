"""Phase 2B follow-up: no raw error text in the Live path, bounded usage flush.

Fully mocked: no Gemini, no audio, no billing.
"""

import asyncio
import contextlib
import io
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import live_usage
from core.live_usage import LiveUsageLedger
from tests.test_emergency_shutdown import Base, RecordingSession, ScriptedLive
from tests.test_live_support import until

MARKER = "PROJECT-MARKER-4711"


def usage_msg(prompt=5, response=5):
    return SimpleNamespace(usage_metadata=SimpleNamespace(
        prompt_token_count=prompt, response_token_count=response))


class SafeErrorOutput(Base):
    async def test_reconnect_error_prints_type_only(self):
        live = ScriptedLive([RuntimeError(f"boom {MARKER}"), RecordingSession()])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.run_with(live):
            task = asyncio.ensure_future(self.jl.run())
            self.assertTrue(await until(lambda: live.calls >= 2))
            self.jl.request_shutdown()
            await asyncio.wait_for(task, 10)
        seen = out.getvalue() + err.getvalue() + self.logs()
        self.assertNotIn(MARKER, seen)
        self.assertNotIn("Traceback", seen)
        self.assertIn("RuntimeError", seen)

    async def test_terminal_error_prints_type_only(self):
        live = ScriptedLive([RuntimeError(f"1008 None. free tier {MARKER}")])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.run_with(live):
            await asyncio.wait_for(self.jl.run(), 5)
        seen = out.getvalue() + err.getvalue() + self.logs()
        self.assertNotIn(MARKER, seen)
        self.assertNotIn("Traceback", seen)

    async def test_receive_loop_error_prints_type_only(self):
        class Boom:
            async def receive(self):
                raise ValueError(f"bad frame {MARKER}")
                yield  # pragma: no cover

        self.jl.session = Boom()  # pyright: ignore[reportAttributeAccessIssue]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(ValueError):
                await self.jl._receive_audio()
        seen = out.getvalue() + err.getvalue()
        self.assertNotIn(MARKER, seen)
        self.assertNotIn("Traceback", seen)
        self.assertIn("ValueError", seen)


class BoundedFlush(unittest.TestCase):
    def test_flush_times_out_and_reports_false(self):
        import tempfile
        gate = threading.Event()
        with tempfile.TemporaryDirectory() as d:
            ledger = LiveUsageLedger(Path(d) / "j.db")
            self.addCleanup(ledger.close)
            self.addCleanup(gate.set)
            with patch.object(LiveUsageLedger, "_write",
                              lambda *_a: gate.wait(5)):
                ledger.observe("c", usage_msg())
                started = time.monotonic()
                self.assertFalse(ledger.flush(timeout=0.2))
                self.assertLess(time.monotonic() - started, 2)
                gate.set()
                self.assertTrue(ledger.flush(timeout=3))

    def test_flush_without_pending_work_is_true(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ledger = LiveUsageLedger(Path(d) / "j.db")
            self.addCleanup(ledger.close)
            self.assertTrue(ledger.flush(timeout=0.2))

    def test_module_flush_without_ledger_is_true(self):
        live_usage.reset_for_tests()
        self.assertTrue(live_usage.flush(timeout=0.1))


class ShutdownWithStuckLedger(Base):
    async def test_shutdown_is_bounded_and_loop_stays_responsive(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.addCleanup(live_usage.reset_for_tests)
        live_usage.reset_for_tests()
        live = ScriptedLive([RecordingSession()])
        ticks = []

        async def ticker():
            while True:
                ticks.append(1)
                await asyncio.sleep(0.02)

        with self.run_with(live), \
                patch.object(self.main, "LIVE_USAGE_FLUSH_TIMEOUT_S", 0.4), \
                patch.object(LiveUsageLedger, "_write", lambda *_a: gate.wait(8)):
            task = asyncio.ensure_future(self.jl.run())
            await until(lambda: self.jl.session is not None)
            live_usage.observe(self.jl._usage_conn_id, usage_msg())
            self.jl.request_shutdown()
            tick_task = asyncio.ensure_future(ticker())
            started = time.monotonic()
            await asyncio.wait_for(task, 6)
            elapsed = time.monotonic() - started
            tick_task.cancel()
            gate.set()
        self.assertLess(elapsed, 3, "kapanış takılı deftere süresiz beklememeli")
        self.assertGreater(len(ticks), 5, "event loop bloke olmamalı")
        self.assertTrue(self.jl.runtime.jobs._closed, "cleanup yine de çalışmalı")
        self.pya.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
