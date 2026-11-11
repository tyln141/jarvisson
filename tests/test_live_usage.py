"""S1-06: Gemini Live kullanım gözlem defteri (gerçek SDK nesneleri, sahte nesneler, eksik metadata).

Gerçek API çağrısı yok; yalnızca kurulu google-genai tipleri çevrimdışı kurulur.
"""

import asyncio
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import live_usage
from core.live_usage import LiveUsageLedger, parse_usage


def rows(path):
    if not Path(path).exists():
        return []
    db = sqlite3.connect(str(path))
    try:
        return db.execute(
            "SELECT connection_id, prompt_tokens, response_tokens, total_tokens, thoughts_tokens,"
            " tool_use_tokens, cached_tokens, details FROM live_usage ORDER BY rowid").fetchall()
    except sqlite3.OperationalError:  # lazy: table is created on the first real snapshot
        return []
    finally:
        db.close()


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "jarvis.db"
        self.ledger = LiveUsageLedger(self.path)
        self.addCleanup(self.ledger.close)

    def feed(self, conn, usage, **extra):
        ok = self.ledger.observe(conn, SimpleNamespace(usage_metadata=usage, **extra))
        self.ledger.flush()
        return ok


class G1RealSdkObjects(LedgerCase):
    def setUp(self):
        super().setUp()
        try:
            from google.genai import types
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"google-genai yok: {exc}")
        self.types = types

    def test_full_message_parsed_with_modalities(self):
        t = self.types
        msg = t.LiveServerMessage(usage_metadata=t.UsageMetadata(
            prompt_token_count=100, response_token_count=40, total_token_count=150,
            thoughts_token_count=10,
            response_tokens_details=[t.ModalityTokenCount(modality=t.MediaModality.AUDIO, token_count=35),
                                     t.ModalityTokenCount(modality=t.MediaModality.TEXT, token_count=5)]))
        self.assertTrue(self.ledger.observe("c1", msg))
        self.ledger.flush()
        (row,) = rows(self.path)
        self.assertEqual(row[1:5], (100, 40, 150, 10))
        self.assertIn("AUDIO", row[7])
        self.assertIn("35", row[7])

    def test_partial_message_keeps_unknown_as_null(self):
        t = self.types
        self.assertTrue(self.ledger.observe("c1", t.LiveServerMessage(
            usage_metadata=t.UsageMetadata(total_token_count=77))))
        self.ledger.flush()
        (row,) = rows(self.path)
        self.assertEqual(row[1:7], (None, None, 77, None, None, None))

    def test_empty_usage_metadata_and_none_write_nothing(self):
        t = self.types
        self.assertFalse(self.ledger.observe("c1", t.LiveServerMessage(usage_metadata=t.UsageMetadata())))
        self.assertFalse(self.ledger.observe("c1", t.LiveServerMessage()))
        self.ledger.flush()
        self.assertEqual(rows(self.path), [])

    def test_sdk_field_names_are_the_ones_we_read(self):
        fields = self.types.UsageMetadata.model_fields
        for name in live_usage.FIELDS:
            self.assertIn(name, fields)
        self.assertNotIn("candidates_token_count", fields)


class G2FakeObjects(LedgerCase):
    def test_bad_types_become_unknown(self):
        usage = SimpleNamespace(prompt_token_count="12", response_token_count=-5, total_token_count=True,
                                thoughts_token_count=3.5, tool_use_prompt_token_count=None,
                                cached_content_token_count=8)
        snap = parse_usage(usage)
        assert snap is not None
        self.assertEqual(snap["fields"], {"prompt_token_count": None, "response_token_count": None,
                                          "total_token_count": None, "thoughts_token_count": None,
                                          "tool_use_prompt_token_count": None,
                                          "cached_content_token_count": 8})

    def test_missing_attribute_entirely_is_fine(self):
        self.assertFalse(self.ledger.observe("c", SimpleNamespace()))
        self.assertIsNone(parse_usage(SimpleNamespace()))
        self.assertIsNone(parse_usage(None))
        self.assertEqual(rows(self.path) if self.path.exists() else [], [])

    def test_total_is_never_derived(self):
        snap = parse_usage(SimpleNamespace(prompt_token_count=10, response_token_count=5))
        assert snap is not None
        self.assertIsNone(snap["fields"]["total_token_count"])


class G3MissingMetadata(LedgerCase):
    def test_no_zero_is_ever_written_for_unknown(self):
        self.feed("c", SimpleNamespace(prompt_token_count=5))
        (row,) = rows(self.path)
        self.assertEqual(row[1], 5)
        self.assertTrue(all(v is None for v in row[2:7]))

    def test_explicit_zero_is_kept_as_zero(self):
        self.feed("c", SimpleNamespace(thoughts_token_count=0, total_token_count=9))
        (row,) = rows(self.path)
        self.assertEqual(row[4], 0)


class G4Duplicates(LedgerCase):
    def test_identical_consecutive_snapshot_written_once(self):
        u = SimpleNamespace(total_token_count=10)
        self.feed("c1", u)
        self.assertFalse(self.feed("c1", SimpleNamespace(total_token_count=10)))
        self.assertEqual(len(rows(self.path)), 1)

    def test_changed_snapshot_is_a_new_row(self):
        self.feed("c1", SimpleNamespace(total_token_count=10))
        self.feed("c1", SimpleNamespace(total_token_count=25))
        self.assertEqual([r[3] for r in rows(self.path)], [10, 25])

    def test_same_values_on_new_connection_are_independent(self):
        self.feed("c1", SimpleNamespace(total_token_count=10))
        self.feed("c2", SimpleNamespace(total_token_count=10))
        self.assertEqual([r[0] for r in rows(self.path)], ["c1", "c2"])


class G5Connection(LedgerCase):
    def test_new_connection_after_go_away_is_independent_and_nothing_extrapolated(self):
        self.feed("c1", SimpleNamespace(total_token_count=100))
        self.feed("c1", None, go_away=SimpleNamespace(time_left="5s"))
        self.feed("c2", SimpleNamespace(total_token_count=7))
        self.assertEqual([(r[0], r[3]) for r in rows(self.path)], [("c1", 100), ("c2", 7)])

    def test_generated_connection_ids_are_unique(self):
        self.assertNotEqual(live_usage.new_connection_id(), live_usage.new_connection_id())


class G6Resilience(LedgerCase):
    def test_hostile_usage_object_never_raises(self):
        class Boom:
            def __getattr__(self, name):
                raise RuntimeError("boom")
        self.assertFalse(self.ledger.observe("c", SimpleNamespace(usage_metadata=Boom())))

        class BoomResp:
            @property
            def usage_metadata(self):
                raise RuntimeError("boom")
        self.assertFalse(self.ledger.observe("c", BoomResp()))

    def test_db_write_failure_does_not_raise_and_logs_once_per_connection(self):
        logs = []
        with patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("disk")):
            ledger = LiveUsageLedger(Path(self.dir.name) / "x.db")
            for i in range(3):
                ledger.observe("c1", SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=i + 1)),
                               log=lambda m, **k: logs.append(m))
                ledger.flush()
            ledger.observe("c1", SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=99)),
                           log=lambda m, **k: logs.append(m))
            ledger.close()
        self.assertLessEqual(len(logs), 1)

    def test_queue_overflow_drops_oldest_and_counts(self):
        ledger = LiveUsageLedger(Path(self.dir.name) / "o.db", max_queue=2, autostart=False)
        self.addCleanup(ledger.close)
        for i in range(5):
            ledger.observe("c", SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=i + 1)))
        self.assertEqual(ledger.dropped, 3)

    def test_observe_does_not_block_on_slow_writer(self):
        import time
        ledger = LiveUsageLedger(Path(self.dir.name) / "s.db", autostart=False)
        self.addCleanup(ledger.close)
        t0 = time.monotonic()
        for i in range(50):
            ledger.observe("c", SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=i + 1)))
        self.assertLess(time.monotonic() - t0, 1.0)


class FlagAndModule(unittest.TestCase):
    def test_module_observe_respects_flag_and_swallows_errors(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, {"JARVIS_DATA_DIR": tmp, "JARVIS_FEATURE_LIVE_USAGE": "0"}):
            live_usage.reset_for_tests()
            self.assertFalse(live_usage.observe("c", SimpleNamespace(
                usage_metadata=SimpleNamespace(total_token_count=1))))
            self.assertFalse((Path(tmp) / "jarvis.db").exists())
        live_usage.reset_for_tests()

    def test_flag_default_is_observation_only_on(self):
        from core import features
        self.assertTrue(features.DEFAULTS["live_usage"])

    def test_latest_observation_for_hud(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"JARVIS_DATA_DIR": tmp}):
            live_usage.reset_for_tests()
            live_usage.observe("c", SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=5)))
            live_usage.flush()
            latest = live_usage.latest_observation()
            assert latest is not None
            self.assertEqual(latest["fields"]["total_token_count"], 5)
            live_usage.reset_for_tests()


class G8PlannerPath(unittest.TestCase):
    def test_thoughts_added_only_when_known(self):
        try:
            from google.genai import types
        except Exception as exc:  # pragma: no cover
            self.skipTest(str(exc))
        known = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=10, candidates_token_count=20, thoughts_token_count=7)
        unknown = types.GenerateContentResponseUsageMetadata(prompt_token_count=10, candidates_token_count=20)
        self.assertEqual(live_usage.planner_tokens(known), (10, 27))
        self.assertEqual(live_usage.planner_tokens(unknown), (10, 20))
        self.assertEqual(live_usage.planner_tokens(None), (0, 0))
        self.assertEqual(live_usage.planner_tokens(SimpleNamespace(prompt_token_count="x")), (0, 0))


class G6bReceiveLoopKeepsRunning(unittest.IsolatedAsyncioTestCase):
    async def test_receive_audio_survives_broken_usage_metadata(self):
        from unittest.mock import MagicMock

        import main
        from tests.test_live_support import FakeSession, response
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"JARVIS_DATA_DIR": tmp}):
            live_usage.reset_for_tests()
            ui = MagicMock()
            ui.on_shutdown = None
            ui.muted = False
            jl = main.JarvisLive(ui)
            jl._loop = asyncio.get_running_loop()
            jl._restart_async = asyncio.Event()
            jl.audio_in_queue = asyncio.Queue()

            class Boom:
                def __getattr__(self, name):
                    raise RuntimeError("boom")

            marker = SimpleNamespace(go_away=SimpleNamespace(time_left="1s"))
            jl.session = FakeSession([  # type: ignore[assignment]
                response(usage_metadata=Boom()),
                response(usage_metadata=SimpleNamespace(total_token_count=3)),
                response(go_away=marker.go_away)])
            task = asyncio.create_task(jl._receive_audio())
            try:
                for _ in range(200):
                    if jl._restart_async.is_set():
                        break
                    await asyncio.sleep(0.01)
                reached = jl._restart_async.is_set()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                live_usage.flush()
                latest = live_usage.latest_observation()
                assert latest is not None
                self.assertEqual(latest["fields"]["total_token_count"], 3)
                self.assertTrue(reached, "döngü sonraki mesajlara ulaşmalı")
            finally:
                live_usage.reset_for_tests()
                jl._cancel_background_calls()
                jl.runtime.close()
                main.runtime_mod.set_runtime(None)


if __name__ == "__main__":
    unittest.main()
