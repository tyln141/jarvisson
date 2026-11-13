"""S2-03: Live usage -> BudgetManager bridge. Fully mocked; no API, no audio.

Whether ``usage_metadata`` on Live messages is cumulative or incremental is NOT
verified against a real session. These tests prove the bridge behaves correctly
*for each declared mode*; they say nothing about which mode the real service uses.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import live_usage
from core.live_usage import LiveUsageLedger, budget_mode
from core.models import BudgetManager


def msg(prompt=None, response=None, thoughts=None, total=None):
    return SimpleNamespace(usage_metadata=SimpleNamespace(
        prompt_token_count=prompt, response_token_count=response,
        thoughts_token_count=thoughts, total_token_count=total))


class Base(unittest.TestCase):
    mode = "cumulative"

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        path = Path(self.dir.name) / "jarvis.db"
        limits = {"daily": 1000, "monthly": 10_000, "per_task": 600}
        self.budget = BudgetManager(path, limits)
        self.ledger = LiveUsageLedger(
            path, budget=self.budget, mode_getter=lambda: self.mode)
        self.addCleanup(self.budget.close)
        self.addCleanup(self.ledger.close)

    def feed(self, conn, message):
        queued = self.ledger.observe(conn, message)
        self.ledger.flush()
        return queued

    def used(self):
        return self.budget.used_today()


class ModeResolution(unittest.TestCase):
    def test_default_is_off_and_invalid_values_are_off(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JARVIS_LIVE_USAGE_MODE", None)
            self.assertIsNone(budget_mode())
        for bad in ("", "1", "total", "yes"):
            with patch.dict(os.environ, {"JARVIS_LIVE_USAGE_MODE": bad}):
                self.assertIsNone(budget_mode())

    def test_explicit_modes(self):
        for value in ("cumulative", "incremental", " Cumulative "):
            with patch.dict(os.environ, {"JARVIS_LIVE_USAGE_MODE": value}):
                self.assertEqual(budget_mode(), value.strip().lower())


class OffByDefault(Base):
    mode = None

    def test_nothing_is_counted_when_mode_unset(self):
        self.assertTrue(self.feed("c1", msg(prompt=100, response=50)))
        self.assertEqual(self.used(), 0)


class Cumulative(Base):
    mode = "cumulative"

    def test_growing_totals_count_only_the_difference(self):
        self.feed("c1", msg(prompt=100, response=10))
        self.feed("c1", msg(prompt=150, response=40))
        self.feed("c1", msg(prompt=150, response=90))
        self.assertEqual(self.used(), 150 + 90)

    def test_repeated_identical_notification_is_not_double_counted(self):
        self.feed("c1", msg(prompt=100, response=10))
        self.assertFalse(self.feed("c1", msg(prompt=100, response=10)))
        self.assertEqual(self.used(), 110)

    def test_a_decrease_is_treated_as_a_counter_reset(self):
        self.feed("c1", msg(prompt=100, response=100))
        self.feed("c1", msg(prompt=30, response=20))
        self.assertEqual(self.used(), 200 + 50)

    def test_connections_are_independent(self):
        self.feed("c1", msg(prompt=100, response=0))
        self.feed("c2", msg(prompt=100, response=0))
        self.assertEqual(self.used(), 200)

    def test_unknown_component_is_never_counted_as_zero_progress_reset(self):
        self.feed("c1", msg(prompt=100, response=50))
        self.feed("c1", msg(prompt=None, response=80))
        self.assertEqual(self.used(), 100 + 80)

    def test_thoughts_are_added_to_output_and_total_is_never_used(self):
        self.feed("c1", msg(prompt=10, response=5, thoughts=7, total=99999))
        self.assertEqual(self.used(), 22)

    def test_end_connection_forgets_state(self):
        self.feed("c1", msg(prompt=100, response=0))
        self.ledger.end_connection("c1")
        self.feed("c1", msg(prompt=100, response=0))  # same id reused: new baseline
        self.assertEqual(self.used(), 200)


class Incremental(Base):
    mode = "incremental"

    def test_each_distinct_snapshot_is_added(self):
        self.feed("c1", msg(prompt=100, response=10))
        self.feed("c1", msg(prompt=20, response=5))
        self.assertEqual(self.used(), 135)

    def test_identical_consecutive_snapshot_is_dropped_as_possible_duplicate(self):
        self.feed("c1", msg(prompt=100, response=10))
        self.feed("c1", msg(prompt=100, response=10))
        self.assertEqual(self.used(), 110)  # conservative: undercount over double count

    def test_known_limitation_two_genuine_equal_reports_are_undercounted(self):
        """DATA LOSS by design: if the service really sends the same increment twice,
        the second is indistinguishable from a re-sent notification and is lost.
        This documents the limitation; it is not a claim of correct counting."""
        self.feed("c1", msg(prompt=50, response=5))   # genuine increment
        self.feed("c1", msg(prompt=50, response=5))   # genuine, equal increment
        true_usage = 110
        self.assertEqual(self.used(), 55)
        self.assertLess(self.used(), true_usage)

    def test_equal_reports_separated_by_a_different_one_are_both_counted(self):
        self.feed("c1", msg(prompt=50, response=5))
        self.feed("c1", msg(prompt=1, response=1))
        self.feed("c1", msg(prompt=50, response=5))
        self.assertEqual(self.used(), 55 + 2 + 55)


class Safety(Base):
    def test_message_without_usage_counts_nothing(self):
        self.assertFalse(self.feed("c1", SimpleNamespace(usage_metadata=None)))
        self.assertEqual(self.used(), 0)

    def test_closed_budget_never_raises_or_kills_the_ledger(self):
        self.budget.close()
        self.feed("c1", msg(prompt=10, response=10))
        self.feed("c1", msg(prompt=20, response=20))  # worker still alive
        self.assertIsNotNone(self.ledger.latest)

    def test_budget_row_is_labelled_live_and_has_no_task(self):
        self.feed("c1", msg(prompt=1, response=2))
        row = self.budget._db.execute("SELECT model, task_id FROM usage").fetchone()
        self.assertEqual(tuple(row), ("gemini-live", ""))

    def test_live_usage_reduces_generate_content_headroom(self):
        from core.models import BudgetExceeded
        self.feed("c1", msg(prompt=900, response=100))
        with self.assertRaises(BudgetExceeded):
            self.budget.check(None, 1)

    def test_no_budget_means_pure_observation(self):
        ledger = LiveUsageLedger(
            Path(self.dir.name) / "o.db", mode_getter=lambda: "cumulative")
        self.addCleanup(ledger.close)
        self.assertTrue(ledger.observe("c", msg(prompt=5, response=5)))
        ledger.flush()


class ModuleEntry(unittest.TestCase):
    def test_module_observe_accepts_budget_and_end_connection(self):
        with tempfile.TemporaryDirectory() as d, \
                patch.dict(os.environ, {"JARVIS_DATA_DIR": d,
                                        "JARVIS_LIVE_USAGE_MODE": "cumulative"}):
            live_usage.reset_for_tests()
            budget = BudgetManager(Path(d) / "jarvis.db", {"daily": 1000})
            try:
                live_usage.observe("c", msg(prompt=10, response=5), budget=budget)
                live_usage.observe("c", msg(prompt=10, response=5), budget=budget)
                live_usage.flush()
                self.assertEqual(budget.used_today(), 15)
                live_usage.end_connection("c")
            finally:
                live_usage.reset_for_tests()
                budget.close()


if __name__ == "__main__":
    unittest.main()
