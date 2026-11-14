"""P1-1: a spoken user turn clears the untrusted-content taint (like a typed one).

No real Gemini or microphone: the Live session is a scripted fake.
"""

import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def server_content(**kw):
    base = dict(
        interrupted=False,
        output_transcription=None,
        input_transcription=None,
        turn_complete=False,
        generation_complete=False,
        model_turn=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def response(**kw):
    base = dict(
        tool_call=None,
        data=None,
        server_content=None,
        session_resumption_update=None,
        go_away=None,
        tool_call_cancellation=None,
        usage_metadata=None,
    )
    base.update(kw)
    return SimpleNamespace(**base)


class FakeSession:
    def __init__(self, responses):
        self.responses = responses

    async def receive(self):
        for item in self.responses:
            yield item
            await asyncio.sleep(0)
        await asyncio.sleep(3600)


async def until(predicate, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


class VoiceTurnTaintTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import main

        self.main = main
        self.data = tempfile.TemporaryDirectory()
        env = patch.dict(os.environ, {"JARVIS_DATA_DIR": self.data.name})
        env.start()
        self.addCleanup(env.stop)
        self.ui = MagicMock()
        self.ui.on_shutdown = None
        self.ui.muted = False
        self.jl = main.JarvisLive(self.ui)
        self.jl.audio_in_queue = asyncio.Queue()
        self.addCleanup(self.data.cleanup)
        self.addCleanup(main.runtime_mod.set_runtime, None)
        self.addCleanup(self.jl.runtime.close)

    async def feed(self, responses):
        self.jl.session = FakeSession(responses)  # type: ignore[assignment]
        task = asyncio.ensure_future(self.jl._receive_audio())
        self.addCleanup(task.cancel)

    async def test_spoken_input_transcription_clears_the_taint(self):
        self.jl.agent_core.mark_untrusted("ekran içeriği")
        self.assertTrue(self.jl.agent_core.gateway.tainted)
        heard = server_content(
            input_transcription=SimpleNamespace(text="dosyayı kaydet")
        )
        await self.feed([response(server_content=heard)])
        self.assertTrue(await until(lambda: not self.jl.agent_core.gateway.tainted))

    async def test_model_speech_alone_does_not_clear_the_taint(self):
        self.jl.agent_core.mark_untrusted("ekran içeriği")
        said = server_content(output_transcription=SimpleNamespace(text="tamam"))
        await self.feed([response(server_content=said)])
        await asyncio.sleep(0.2)
        self.assertTrue(self.jl.agent_core.gateway.tainted)

    async def test_blank_transcription_does_not_clear_the_taint(self):
        self.jl.agent_core.mark_untrusted("web içeriği")
        blank = server_content(input_transcription=SimpleNamespace(text="   "))
        await self.feed([response(server_content=blank)])
        await asyncio.sleep(0.2)
        self.assertTrue(self.jl.agent_core.gateway.tainted)


if __name__ == "__main__":
    unittest.main()
