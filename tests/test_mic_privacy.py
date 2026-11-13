"""Phase 2B: Pause releases the microphone device; Mute only stops sending.

Fully mocked: no PyAudio, no audio hardware, no network, no API.
Pause  -> stream stopped (device released), nothing read, wake detector idle.
Mute   -> device stays open, wake detector keeps hearing, nothing is sent.
"""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_live_support import until


class FakeStream:
    def __init__(self, stop_error=None, start_error=None):
        self.active = True
        self.reads = 0
        self.stops = 0
        self.starts = 0
        self.closed = False
        self.stop_error, self.start_error = stop_error, start_error

    def read(self, _frames, **_kw):
        if not self.active:
            raise OSError("read on a stopped stream")
        self.reads += 1
        import time
        time.sleep(0.005)
        return b"\x01\x00" * 16

    def stop_stream(self):
        self.stops += 1
        if self.stop_error:
            raise self.stop_error
        self.active = False

    def start_stream(self):
        self.starts += 1
        if self.start_error:
            raise self.start_error
        self.active = True

    def close(self):
        self.closed = True


class MicPrivacyTests(unittest.IsolatedAsyncioTestCase):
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
        self.jl.out_queue = asyncio.Queue()
        self.feed = MagicMock()
        self.jl._wake_detector = SimpleNamespace(  # pyright: ignore[reportAttributeAccessIssue]
            feed=self.feed)
        self.queue = asyncio.Queue()
        self.jl.out_queue = self.queue
        self.stream = FakeStream()
        self.pya = MagicMock()
        self.pya.open = lambda **_kw: self.stream
        self.patch = patch.object(main, "pya", self.pya)
        self.patch.start()
        self.task = None

    async def asyncTearDown(self):
        if self.task and not self.running.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.patch.stop()
        self.env.stop()
        self.jl.runtime.close()
        await asyncio.sleep(0.05)
        self.data.cleanup()

    def _start(self):
        self.task = asyncio.ensure_future(self.jl._listen_audio())

    @property
    def running(self) -> asyncio.Task:
        if self.task is None:
            raise RuntimeError("task not started")
        return self.task

    async def test_pause_releases_the_device_and_stops_reading(self):
        self._start()
        self.assertTrue(await until(lambda: self.stream.reads >= 2, 3))
        self.jl._paused = True
        self.assertTrue(await until(lambda: self.stream.stops == 1, 3))
        await asyncio.sleep(0.1)  # drain a read that was already in flight
        reads, fed = self.stream.reads, self.feed.call_count
        queued = self.queue.qsize()
        await asyncio.sleep(0.3)
        self.assertFalse(self.stream.active)
        self.assertEqual(self.stream.reads, reads, "duraklatılmışken okuma olmamalı")
        self.assertEqual(self.feed.call_count, fed)
        self.assertEqual(self.queue.qsize(), queued, "ses gönderilmemeli")
        self.assertFalse(self.running.done())
        self.assertFalse(self.stream.closed, "akış kapatılmaz, yalnızca durdurulur")

    async def test_resume_reacquires_the_device_and_sends_again(self):
        self._start()
        await until(lambda: self.stream.reads >= 1, 3)
        self.jl._paused = True
        await until(lambda: self.stream.stops == 1, 3)
        self.jl._paused = False
        self.assertTrue(await until(lambda: self.stream.starts == 1, 3))
        before = self.queue.qsize()
        self.assertTrue(await until(lambda: self.queue.qsize() > before, 3))
        self.assertTrue(self.stream.active)

    async def test_mute_keeps_device_open_and_wake_detector_listening(self):
        self.ui.muted = True
        self._start()
        self.assertTrue(await until(lambda: self.feed.call_count >= 3, 3))
        self.assertEqual(self.stream.stops, 0, "mute cihazı bırakmaz")
        self.assertEqual(self.queue.qsize(), 0, "mute: ses Gemini'ye gitmez")

    async def test_flag_off_restores_old_pause_behaviour(self):
        with patch.dict(os.environ, {"JARVIS_FEATURE_MIC_RELEASE_ON_PAUSE": "0"}):
            self.jl._paused = True
            self._start()
            self.assertTrue(await until(lambda: self.stream.reads >= 3, 3))
        self.assertEqual(self.stream.stops, 0)
        self.assertEqual(self.queue.qsize(), 0)

    async def test_release_failure_falls_back_without_crashing_the_session(self):
        self.stream = FakeStream(stop_error=OSError("stop failed"))
        self.jl._paused = True
        self._start()
        self.assertTrue(await until(lambda: self.stream.reads >= 3, 3))
        self.assertFalse(self.running.done())
        self.assertEqual(self.stream.stops, 1, "yalnızca bir kez denenir")
        self.assertEqual(self.queue.qsize(), 0, "yine de ses gönderilmez")
        logs = " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)
        self.assertIn("serbest bırakılamadı", logs)

    async def test_reacquire_failure_ends_the_task_so_the_session_reconnects(self):
        self.stream = FakeStream(start_error=OSError("busy"))
        self._start()
        await until(lambda: self.stream.reads >= 1, 3)
        self.jl._paused = True
        await until(lambda: self.stream.stops == 1, 3)
        self.jl._paused = False
        # TimeoutError is an OSError too: match the message to prove it is ours.
        with self.assertRaisesRegex(OSError, "busy"):
            await asyncio.wait_for(self.running, 3)
        self.assertTrue(self.stream.closed, "akış finally ile kapanmalı")

    async def test_release_is_announced_with_plain_wording(self):
        self._start()
        await until(lambda: self.stream.reads >= 1, 3)
        self.jl._paused = True
        await until(lambda: self.stream.stops == 1, 3)
        logs = " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)
        self.assertIn("Mikrofon cihazı serbest bırakıldı", logs)


if __name__ == "__main__":
    unittest.main()
