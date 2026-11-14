"""P1-4: the Agent gets accurate status for switched-off features."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import feature_status

FLAGS = ("routines", "feed_network", "dev_self_modify")


def env(**flags):
    values = {f"JARVIS_FEATURE_{k.upper()}": v for k, v in flags.items()}
    return patch.dict(os.environ, values)


class SummaryTests(unittest.TestCase):
    def test_disabled_features_are_listed_as_unavailable(self):
        with env(routines="0", feed_network="0", dev_self_modify="0"):
            text = feature_status.summary()
        for flag in FLAGS:
            self.assertIn(flag, text)
        self.assertEqual(text.count("KAPALI"), 3)
        self.assertNotIn("AÇIK", text)

    def test_enabled_feature_is_reported_open(self):
        with env(routines="1", feed_network="0", dev_self_modify="0"):
            text = feature_status.summary()
        self.assertEqual(text.count("AÇIK"), 1)
        self.assertEqual(text.count("KAPALI"), 2)

    def test_closed_text_says_not_to_promise(self):
        with env(routines="0"):
            note = feature_status.closed_note("routines")
        self.assertIn("çalışmaz", note)

    def test_open_feature_has_no_closed_note(self):
        with env(routines="1"):
            self.assertEqual(feature_status.closed_note("routines"), "")

    def test_unknown_feature_has_no_note(self):
        self.assertEqual(feature_status.closed_note("nope"), "")

    def test_summary_never_contains_secrets_or_paths(self):
        with env(routines="0"):
            text = feature_status.summary()
        self.assertNotIn(os.path.expanduser("~"), text)


class RoutineProposeTests(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.TemporaryDirectory()
        self.addCleanup(self.data.cleanup)
        patcher = patch.dict(os.environ, {"JARVIS_DATA_DIR": self.data.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def propose(self):
        from core.tool_registry import ToolSpec
        from tools import routine_tools

        read_spec = ToolSpec("routine_list", "", {}, risk_level="read")
        with patch.object(routine_tools, "_spec_of", return_value=read_spec):
            return self._propose(routine_tools)

    def _propose(self, routine_tools):
        return routine_tools.routine_propose(
            {
                "name": "kontrol",
                "every_minutes": 60,
                "steps": [{"tool": "routine_list", "args_json": "{}"}],
            }
        )

    def test_proposal_says_it_will_not_run_while_the_scheduler_is_off(self):
        with env(routines="0"):
            result = self.propose()
        self.assertIn("KAPALI", result)
        self.assertIn("çalışmaz", result)

    def test_proposal_has_no_warning_when_the_scheduler_is_on(self):
        with env(routines="1"):
            result = self.propose()
        self.assertNotIn("KAPALI", result)


class StatusToolTests(unittest.TestCase):
    def test_tool_is_read_only_and_reports_the_summary(self):
        from tools import status_tools

        defs = {d.name: d for d in status_tools.TOOLS}
        self.assertEqual(defs["feature_status"].risk, "read")
        with env(routines="0", feed_network="0", dev_self_modify="0"):
            self.assertIn("KAPALI", defs["feature_status"].handler({}))

    def test_prompt_tells_the_model_not_to_promise_closed_features(self):
        prompt = (
            Path(__file__).resolve().parents[1] / "core" / "prompt.txt"
        ).read_text(encoding="utf-8")
        self.assertIn("feature_status", prompt)
        self.assertIn("KAPALI", prompt)


if __name__ == "__main__":
    unittest.main()
