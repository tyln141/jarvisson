"""P1-2: desktop dry-run previews are harmless; real desktop input still asks."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.policy import PolicyEngine
from core.tool_registry import ToolSpec

TOOLS = ("desktop_act", "desktop_launch_app")


def spec(name: str) -> ToolSpec:
    return ToolSpec(name, "", {}, risk_level="high")


class DesktopPreviewPolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = PolicyEngine()

    def decide(self, name, args, **kw):
        return self.policy.evaluate(spec(name), args, **kw)

    def test_default_call_is_a_preview_and_is_allowed(self):
        for name in TOOLS:
            with self.subTest(name=name):
                self.assertEqual(self.decide(name, {"app": "x"}).action, "allow")

    def test_explicit_dry_run_true_is_allowed(self):
        for name in TOOLS:
            with self.subTest(name=name):
                d = self.decide(name, {"app": "x", "dry_run": True})
                self.assertEqual(d.action, "allow")
                self.assertEqual(d.risk, "read")

    def test_preview_is_allowed_even_when_context_is_tainted(self):
        self.assertEqual(
            self.decide("desktop_act", {"app": "x"}, tainted=True).action, "allow"
        )

    def test_real_input_still_requires_approval(self):
        for name in TOOLS:
            with self.subTest(name=name):
                d = self.decide(name, {"app": "x", "dry_run": False})
                self.assertEqual(d.action, "confirm")
                self.assertEqual(d.risk, "high")

    def test_only_a_literal_false_makes_it_real(self):
        # same predicate as the handler: anything but False stays a preview
        self.assertEqual(
            self.decide("desktop_act", {"dry_run": "false"}).action, "allow"
        )
        self.assertEqual(self.decide("desktop_act", {"dry_run": 0}).action, "allow")
        self.assertEqual(
            self.decide("desktop_act", {"dry_run": False}).action, "confirm"
        )

    def test_advisor_mode_still_denies_previews(self):
        policy = PolicyEngine(autonomy="L0")
        self.assertEqual(
            policy.evaluate(spec("desktop_act"), {"app": "x"}).action, "deny"
        )

    def test_other_high_tools_are_not_affected(self):
        other = ToolSpec("something_else", "", {}, risk_level="high")
        self.assertEqual(self.policy.evaluate(other, {}).action, "confirm")

    def test_registry_risk_of_the_real_tools_is_unchanged(self):
        from tools import desktop_tools

        defs = {d.name: d for d in desktop_tools.TOOLS}
        for name in TOOLS:
            self.assertEqual(defs[name].risk, "high")


if __name__ == "__main__":
    unittest.main()
