"""
Çift alkış tetikleyici.
2 saniye içinde 2 alkış → on_wake() çağırır.
"""

import math
import struct
import time
from typing import Callable

CLAP_THRESHOLD = 1800       # Int16 RMS eşiği
CLAP_MIN_GAP   = 0.12       # Aynı alkışın çerçevelere yayılmasını önler
CLAP_WINDOW    = 2.0        # İki alkış bu kadar saniye içinde olmalı


def _rms(data: bytes) -> float:
    count = len(data) // 2
    if count == 0:
        return 0.0
    shorts = struct.unpack(f"{count}h", data)
    return math.sqrt(sum(s * s for s in shorts) / count)


class WakeGestureDetector:
    """Detect the same double-clap gesture from an existing audio stream.

    The old listener opened a second PyAudio input stream while Gemini Live
    already owned the microphone.  The Live loop now feeds microphone chunks
    here so there is exactly one input stream for the process.
    """

    def __init__(self, on_wake: Callable[[], None]):
        self._on_wake = on_wake
        self._clap_times: list[float] = []

    def feed(self, data: bytes) -> None:
        rms = _rms(data)
        now = time.monotonic()
        self._clap_times = [t for t in self._clap_times if now - t < CLAP_WINDOW]

        if rms <= CLAP_THRESHOLD:
            return
        if self._clap_times and (now - self._clap_times[-1]) <= CLAP_MIN_GAP:
            return

        self._clap_times.append(now)
        print(f"[Wake] Clap #{len(self._clap_times)}")
        if len(self._clap_times) >= 2:
            self._clap_times.clear()
            print("[Wake] Double clap - bringing JARVIS forward")
            self._on_wake()
