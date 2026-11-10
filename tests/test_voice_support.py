import struct
import unittest
from unittest.mock import patch

from wakeup_listener import WakeGestureDetector


class VoiceSupportTests(unittest.TestCase):
    def test_double_clap_detector_uses_existing_audio_chunks(self):
        calls = []
        detector = WakeGestureDetector(lambda: calls.append("wake"))
        loud_chunk = struct.pack("<1024h", *([3000] * 1024))

        with patch("wakeup_listener.time.monotonic", side_effect=(0.0, 0.3)):
            detector.feed(loud_chunk)
            detector.feed(loud_chunk)

        self.assertEqual(calls, ["wake"])


if __name__ == "__main__":
    unittest.main()
