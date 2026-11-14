"""P0-4: startup wiring. Failures must be visible, the UI mode must be explainable.

No real Gemini, microphone or network. JarvisLive/ui are replaced by fakes.
"""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ui as ui_module
from core import features
from tests.test_single_window import SingleWindowBase


class FeatureSourceTests(unittest.TestCase):
    def test_environment_wins_and_is_reported(self):
        with patch.dict(os.environ, {"JARVIS_FEATURE_CONTROL_CENTER": "0"}):
            self.assertEqual(features.source("control_center"), "env")

    def test_user_config_is_reported(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JARVIS_FEATURE_CONTROL_CENTER", None)
            result = features.source(
                "control_center", config_reader=lambda: {"control_center": False}
            )
        self.assertEqual(result, "config")

    def test_default_is_reported(self):
        os.environ.pop("JARVIS_FEATURE_CONTROL_CENTER", None)
        self.assertEqual(
            features.source("control_center", config_reader=dict), "default"
        )

    def test_source_agrees_with_is_enabled(self):
        with patch.dict(os.environ, {"JARVIS_FEATURE_CONTROL_CENTER": "0"}):
            self.assertFalse(features.is_enabled("control_center"))


class StartupEngineTests(unittest.TestCase):
    def setUp(self):
        import main

        self.main = main
        self.ui = MagicMock()
        self.ui.wait_for_api_key.return_value = True
        self.holder: dict = {}

    def test_engine_construction_failure_is_visible_and_ends_the_app(self):
        class Boom(Exception):
            pass

        def explode(_ui):
            raise Boom("gizli-ayrinti")

        with (
            patch.object(self.main, "JarvisLive", explode),
            patch.object(self.main, "_run_engine") as run,
        ):
            self.main._start_engine(self.ui, self.holder, True)
        run.assert_not_called()
        self.assertNotIn("instance", self.holder)
        self.ui.report_fatal.assert_called_once()
        shown = str(self.ui.report_fatal.call_args.args[0])
        self.assertIn("Boom", shown)
        self.assertNotIn("gizli-ayrinti", shown)
        logged = " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)
        self.assertIn("ERR", logged)
        self.assertNotIn("gizli-ayrinti", logged)
        self.ui._dispatch_ui.assert_any_call(self.ui._shutdown)

    def test_missing_api_key_returns_without_starting_anything(self):
        self.ui.wait_for_api_key.return_value = False
        with patch.object(self.main, "JarvisLive") as live:
            self.main._start_engine(self.ui, self.holder, True)
        live.assert_not_called()
        self.ui.report_fatal.assert_not_called()

    def test_success_path_opens_the_control_center_then_runs_the_engine(self):
        fake = SimpleNamespace()
        order = []
        self.ui._dispatch_ui.side_effect = lambda fn, *a: order.append(
            ("ui", fn.__name__)
        )
        with (
            patch.object(self.main, "JarvisLive", return_value=fake),
            patch.object(
                self.main,
                "_run_engine",
                side_effect=lambda *_: order.append(("engine",)),
            ),
        ):
            self.main._start_engine(self.ui, self.holder, True)
        self.assertIs(self.holder["instance"], fake)
        self.assertEqual(order, [("ui", "_open_control_center"), ("engine",)])

    def test_legacy_mode_does_not_open_the_control_center(self):
        with (
            patch.object(self.main, "JarvisLive", return_value=SimpleNamespace()),
            patch.object(self.main, "_run_engine"),
        ):
            self.main._start_engine(self.ui, self.holder, False)
        self.ui._dispatch_ui.assert_not_called()

    def test_ui_mode_is_announced_with_its_reason(self):
        with (
            patch.object(self.main, "JarvisLive", return_value=SimpleNamespace()),
            patch.object(self.main, "_run_engine"),
            patch.object(self.main.features, "source", return_value="env"),
        ):
            self.main._start_engine(self.ui, self.holder, False)
        logged = " ".join(str(c.args[0]) for c in self.ui.write_log.call_args_list)
        self.assertIn("eski", logged.lower())
        self.assertIn("JARVIS_FEATURE_CONTROL_CENTER", logged)

    def test_default_mode_text_says_control_center_and_default(self):
        with patch.object(self.main.features, "source", return_value="default"):
            text = self.main._ui_mode_text(True)
        self.assertIn("Kontrol Merkezi", text)
        self.assertIn("varsayılan", text)


class ControlCenterFailureTests(unittest.TestCase):
    def test_failure_in_single_window_is_reported_before_shutdown(self):
        import main

        ui = SimpleNamespace(
            root=object(), _shutdown=MagicMock(), report_fatal=MagicMock()
        )
        with patch("hud.viewmodel.HudViewModel", side_effect=RuntimeError("boom")):
            main._open_control_center(
                cast(Any, ui), SimpleNamespace(runtime=None), True
            )
        ui.report_fatal.assert_called_once()
        self.assertNotIn("boom", str(ui.report_fatal.call_args.args[0]))
        ui._shutdown.assert_called_once()

    def test_failure_with_a_legacy_window_stays_quiet_and_alive(self):
        import main

        ui = SimpleNamespace(
            root=object(), _shutdown=MagicMock(), report_fatal=MagicMock()
        )
        with patch("hud.viewmodel.HudViewModel", side_effect=RuntimeError("boom")):
            main._open_control_center(
                cast(Any, ui), SimpleNamespace(runtime=None), False
            )
        ui.report_fatal.assert_not_called()
        ui._shutdown.assert_not_called()


class ReportFatalTests(SingleWindowBase):
    def test_report_fatal_shows_an_error_dialog_on_the_tk_thread(self):
        with patch.object(ui_module.messagebox, "showerror") as shown:
            self.ui.report_fatal("Ses motoru başlatılamadı (RuntimeError).")
        shown.assert_called_once()
        self.assertIn("Ses motoru", str(shown.call_args.args[1]))

    def test_report_fatal_never_raises_when_the_dialog_fails(self):
        with patch.object(
            ui_module.messagebox, "showerror", side_effect=RuntimeError("x")
        ):
            self.ui.report_fatal("hata")


if __name__ == "__main__":
    unittest.main()
