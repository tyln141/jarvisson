"""Faz 2A: JarvisLive.run() yeniden bağlanma davranışı, tamamen sahte istemciyle (ağ yok, ses yok, API yok).

Bu testler gerçek Gemini Live davranışını DOĞRULAMAZ (NOT_VERIFIED); yalnızca kendi kodumuzun
bağlantı-hata sınıflandırması, yeniden deneme ve bağlantı kimliği mantığını sınar.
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

from tests.test_live_support import FakeSession, response, until


class FakeConnect:
    def __init__(self, owner, session):
        self.owner, self.session = owner, session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


class FakeLive:
    """connect() yields scripted outcomes: an Exception is raised, anything else is a session."""

    def __init__(self, script):
        self.script, self.calls, self.configs = list(script), 0, []

    def connect(self, model, config):
        self.calls += 1
        self.configs.append(config)
        step = self.script.pop(0) if self.script else FakeSession([])
        if isinstance(step, Exception):
            raise step
        return FakeConnect(self, step)


class RunReconnectTests(unittest.IsolatedAsyncioTestCase):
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

        async def idle(*a, **k):
            await asyncio.sleep(3600)

        self.patches = [
            patch.object(self.jl, "_send_realtime", idle),
            patch.object(self.jl, "_listen_audio", idle),
            patch.object(self.jl, "_play_audio", idle),
            patch.object(main, "get_api_key", lambda: "fake-key-for-tests"),
            patch.object(main, "pya", MagicMock()),
            patch.object(main, "delay_for", lambda kind, backoff: 0.01),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        await asyncio.sleep(0.05)
        self.data.cleanup()

    def _client(self, live):
        return SimpleNamespace(aio=SimpleNamespace(live=live))

    async def _run_until(self, live, predicate, timeout=8.0):
        with patch.object(self.main.genai, "Client", lambda **kw: self._client(live)):
            task = asyncio.ensure_future(self.jl.run())
            ok = await until(predicate, timeout)
            self.jl._shutdown_requested.set()
            await asyncio.wait_for(task, 10)
        return ok

    async def test_network_error_then_success_reconnects_and_keeps_resume_handle(self):
        self.jl._resume_handle = "H1"
        live = FakeLive([ConnectionResetError("1006 websocket closed"), FakeSession([])])
        self.assertTrue(await self._run_until(live, lambda: live.calls >= 2))
        self.assertEqual(self.jl._resume_handle, "H1", "ağ hatasında devam tanıtıcısı korunmalı")
        logs = " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)
        self.assertIn("yeniden denenecek", logs)

    async def test_quota_error_drops_resume_handle(self):
        self.jl._resume_handle = "H1"
        live = FakeLive([RuntimeError("429 RESOURCE_EXHAUSTED quota"), FakeSession([])])
        self.assertTrue(await self._run_until(live, lambda: live.calls >= 2))
        self.assertIsNone(self.jl._resume_handle)

    async def test_unsupported_advanced_settings_fall_back_once(self):
        self.jl._advanced_live = True
        live = FakeLive([RuntimeError("1007 invalid_argument: unknown field session_resumption"),
                         FakeSession([])])
        self.assertTrue(await self._run_until(live, lambda: live.calls >= 2))
        self.assertFalse(self.jl._advanced_live)
        self.assertIsNone(live.configs[1].session_resumption)

    async def test_go_away_restarts_with_a_fresh_usage_connection_id(self):
        ids = []
        orig = self.main.live_usage.new_connection_id

        def spy():
            value = orig()
            ids.append(value)
            return value

        first = FakeSession([response(go_away=SimpleNamespace(time_left="1s"))])
        live = FakeLive([first, FakeSession([])])
        with patch.object(self.main.live_usage, "new_connection_id", spy):
            self.assertTrue(await self._run_until(live, lambda: live.calls >= 2 and len(ids) >= 2))
        self.assertEqual(len(set(ids)), len(ids), "her bağlantı yeni kimlik almalı")

    def _logs(self):
        return " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)

    async def _run_to_end(self, live, timeout=5.0):
        """run() must end by itself (terminal error) without a shutdown request."""
        with patch.object(self.main.genai, "Client", lambda **kw: self._client(live)):
            await asyncio.wait_for(self.jl.run(), timeout)

    async def test_1008_billing_stops_reconnect_with_clear_safe_message(self):
        from websockets.exceptions import ConnectionClosedError
        from websockets.frames import Close

        reason = ("free tier is not available for this project. "
                  "please set up billing fake-key-for-tests")
        closed = ConnectionClosedError(Close(1008, reason), None)
        live = FakeLive([closed, FakeSession([])])
        await self._run_to_end(live)
        self.assertEqual(live.calls, 1, "billing hatasında yeniden bağlanılmamalı")
        logs = self._logs()
        self.assertIn("billing", logs.lower())
        self.assertNotIn("fake-key-for-tests", logs)
        self.assertNotIn("free tier is not available", logs,
                         "ham sunucu metni gösterilmemeli")
        self.ui.set_state.assert_any_call("ERROR")
        self.assertIsNone(self.jl.session)
        self.assertIsNone(self.jl.runtime.loop, "kaynaklar kapanmalı")

    async def test_1008_free_tier_eligibility_stops_reconnect(self):
        error = RuntimeError("1008 None. The Gemini API free tier is not available")
        live = FakeLive([error, FakeSession([])])
        await self._run_to_end(live)
        self.assertEqual(live.calls, 1)

    async def test_1008_generic_policy_error_is_terminal_too(self):
        live = FakeLive([RuntimeError("1008 None. policy violation"), FakeSession([])])
        await self._run_to_end(live)
        self.assertEqual(live.calls, 1)
        self.ui.set_state.assert_any_call("ERROR")
        self.assertIn("1008", self._logs())

    async def test_transient_1006_still_reconnects(self):
        from websockets.exceptions import ConnectionClosedError
        from websockets.frames import Close

        live = FakeLive([ConnectionClosedError(Close(1006, ""), None), FakeSession([])])
        self.assertTrue(await self._run_until(live, lambda: live.calls >= 2))

    async def test_auth_error_still_waits_for_a_key_change_instead_of_exiting(self):
        live = FakeLive([RuntimeError("401 Unauthenticated"), FakeSession([])])
        with patch.object(self.main.genai, "Client", lambda **kw: self._client(live)):
            task = asyncio.ensure_future(self.jl.run())
            await asyncio.sleep(0.4)
            self.assertFalse(task.done(), "401: anahtar değişimini beklemeli")
            self.assertEqual(live.calls, 1)
            self.jl._shutdown_requested.set()
            await asyncio.wait_for(task, 10)
        self.assertIn("anahtarı geçersiz", self._logs())

    async def test_client_constructor_error_is_controlled_and_leaks_nothing(self):
        def boom(**kw):
            raise ValueError("bad config fake-key-for-tests")

        with patch.object(self.main.genai, "Client", boom):
            await asyncio.wait_for(self.jl.run(), 5)  # must not raise
        logs = self._logs()
        self.assertNotIn("fake-key-for-tests", logs)
        self.assertIn("istemci", logs.lower())
        self.ui.set_state.assert_any_call("ERROR")
        self.assertIsNone(self.jl.runtime.loop)

    async def test_shutdown_while_waiting_stops_cleanly(self):
        live = FakeLive([ConnectionResetError("1006")] * 50)
        with patch.object(self.main.genai, "Client", lambda **kw: self._client(live)):
            task = asyncio.ensure_future(self.jl.run())
            await asyncio.sleep(0.1)
            self.jl._shutdown_requested.set()
            await asyncio.wait_for(task, 10)
        self.assertIsNone(self.jl.session)


if __name__ == "__main__":
    unittest.main()
