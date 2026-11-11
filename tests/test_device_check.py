"""Faz 2A: cihaz algılama aracı (sahte toplayıcılar; gerçek donanım yok)."""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import device_check as dc


class DeviceCheckTests(unittest.TestCase):
    def test_one_failing_section_does_not_hide_the_others(self):
        def boom():
            raise OSError("no device")

        report = dc.run_checks(collectors={"audio": boom, "system": lambda: {"status": "DETECTED"}})
        self.assertEqual(report["audio"], {"status": "ERROR", "error": "OSError"})
        self.assertEqual(report["system"]["status"], "DETECTED")

    def test_monitor_section_shape(self):
        mon = MagicMock(index=1, primary=True, width=1920, height=1080, left=0, top=0, scale=1.25)
        with patch("engines.system.monitors.list_monitors", return_value=[mon]):
            result = dc.check_monitors()
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["primary_count"], 1)
        self.assertIn("NOT_VERIFIED", result["note"])

    def test_no_monitors_is_reported_not_raised(self):
        with patch("engines.system.monitors.list_monitors", return_value=[]):
            self.assertEqual(dc.check_monitors()["status"], "NONE")

    def test_audio_enumeration_never_opens_a_stream(self):
        pa = MagicMock()
        pa.get_device_count.return_value = 3
        pa.get_device_info_by_index.side_effect = [
            {"name": "Mic", "maxInputChannels": 1, "maxOutputChannels": 0, "hostApi": 2, "defaultSampleRate": 16000},
            {"name": "Spk", "maxInputChannels": 0, "maxOutputChannels": 2, "hostApi": 2, "defaultSampleRate": 48000},
            {"name": "Loop", "maxInputChannels": 2, "maxOutputChannels": 0, "isLoopbackDevice": True,
             "hostApi": 2, "defaultSampleRate": 48000}]
        pa.get_default_input_device_info.return_value = {"name": "Mic"}
        pa.get_default_output_device_info.side_effect = OSError("no default")
        fake = MagicMock(PyAudio=MagicMock(return_value=pa))
        with patch.dict(sys.modules, {"pyaudiowpatch": fake}):
            result = dc.check_audio()
        self.assertEqual((result["inputs"], result["outputs"], result["loopbacks"]), (1, 1, 1))
        self.assertEqual(result["default_input"], "Mic")
        self.assertIsNone(result["default_output"])
        pa.open.assert_not_called()
        pa.terminate.assert_called_once()

    def test_tk_without_smoke_creates_no_window(self):
        with patch("tkinter.Tk") as tk:
            result = dc.check_tk(smoke=False)
        tk.assert_not_called()
        self.assertEqual(result["status"], "DETECTED")

    def test_exit_code_reflects_errors(self):
        with patch.object(dc, "run_checks", return_value={"x": {"status": "ERROR"}}):
            self.assertEqual(dc.main([]), 1)
        with patch.object(dc, "run_checks", return_value={"x": {"status": "DETECTED"}}):
            self.assertEqual(dc.main([]), 0)


if __name__ == "__main__":
    unittest.main()
