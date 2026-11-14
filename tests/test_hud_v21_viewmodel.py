"""HUD V2.1: the view model feeds component status from real readings."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud.viewmodel import HudViewModel
from tests.test_hud import make_runtime


class ComponentStatusViewModelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        env = patch.dict(os.environ, {"JARVIS_DATA_DIR": self.dir.name})
        env.start()
        self.addCleanup(env.stop)
        self.runtime = make_runtime(self.dir.name)
        self.addCleanup(self.runtime.close)
        self.ui = SimpleNamespace(_jarvis_state="LISTENING", muted=False, paused=False)
        self.workspace = SimpleNamespace(roots=lambda: [Path(self.dir.name)])
        self.vm = HudViewModel(self.runtime, self.ui, workspace=self.workspace)

    def status(self, key):
        data = self.vm.component_status()
        return {c.key: c for c in data["components"]}[key]

    def test_reads_ui_flags_workspace_and_registry(self):
        self.ui.muted = True
        self.assertEqual(self.status("voice").state, "Muted")
        self.assertEqual(self.status("workspace").state, "Mounted")
        self.assertIn(
            str(len(self.runtime.registry.names())), self.status("tools").detail
        )

    def test_without_a_ui_nothing_is_reported_connected(self):
        vm = HudViewModel(self.runtime, None, workspace=self.workspace)
        provider = {c.key: c for c in vm.component_status()["components"]}["provider"]
        self.assertNotEqual(provider.state, "Connected")

    def test_missing_api_key_is_not_configured(self):
        with patch("app_config.has_gemini_api_key", return_value=False):
            self.assertEqual(self.status("provider").state, "Not configured")

    def test_unreadable_key_lookup_is_unknown_not_a_guess(self):
        with patch("app_config.has_gemini_api_key", side_effect=OSError):
            self.ui._jarvis_state = None
            self.assertEqual(self.status("provider").level, "unknown")

    def test_scheduler_follows_the_feature_flag(self):
        with patch.dict(os.environ, {"JARVIS_FEATURE_ROUTINES": "0"}):
            self.assertEqual(self.status("scheduler").state, "Disabled")
        with patch.dict(os.environ, {"JARVIS_FEATURE_ROUTINES": "1"}):
            self.assertEqual(self.status("scheduler").state, "Enabled")

    def test_overall_is_derived_and_never_optimal(self):
        overall = self.vm.component_status()["overall"]
        self.assertNotIn("optimal", overall.label.lower())
        self.assertIn(overall.level, {"ok", "unknown", "warn", "error"})

    def test_api_key_value_never_appears_in_the_status(self):
        secret = "AIza" + "Sy" + "FAKE" * 8
        with patch("app_config.get_app_config_value", return_value=secret):
            data = self.vm.component_status()
        self.assertNotIn(secret, repr(data))


if __name__ == "__main__":
    unittest.main()
