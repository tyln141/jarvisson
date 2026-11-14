"""Real-device helpers for Settings.  Tk-free; NOTHING here runs on import.

* ``list_audio_devices`` only enumerates (no stream is opened).
* ``mic_test`` / ``speaker_test`` open a real stream and therefore must only be
  called after the user explicitly approved it in the HUD.
* ``test_gemini_connection`` is a real external API call: approval first.
* ``windows_startup_state`` is a read-only registry query (never writes).
"""

from __future__ import annotations

import array
import math
import os
from typing import Any


def _pyaudio():
    try:
        import pyaudiowpatch as pyaudio  # type: ignore[import-not-found]
    except ImportError:
        import pyaudio  # type: ignore[import-not-found,no-redef]
    return pyaudio


def list_audio_devices() -> dict[str, Any]:
    """{"inputs": [...], "outputs": [...], "default_input", "default_output"}
    or {"error": <ExceptionType>} when the audio stack cannot be read."""
    try:
        pyaudio = _pyaudio()
        pa = pyaudio.PyAudio()
    except Exception as exc:
        return {"error": type(exc).__name__}
    try:
        inputs, outputs = [], []
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            if info.get("isLoopbackDevice"):
                continue
            name = str(info.get("name", "?"))
            if int(info.get("maxInputChannels", 0) or 0) > 0:
                inputs.append(name)
            elif int(info.get("maxOutputChannels", 0) or 0) > 0:
                outputs.append(name)

        def default(kind: str) -> str | None:
            try:
                return str(getattr(pa, f"get_default_{kind}_device_info")()["name"])
            except Exception:
                return None

        return {
            "inputs": inputs,
            "outputs": outputs,
            "default_input": default("input"),
            "default_output": default("output"),
        }
    except Exception as exc:
        return {"error": type(exc).__name__}
    finally:
        pa.terminate()


def peak_level(samples: bytes) -> float:
    """0.0 … 1.0 peak of 16-bit little-endian mono PCM."""
    if not samples:
        return 0.0
    data = array.array("h")
    data.frombytes(samples[: len(samples) - (len(samples) % 2)])
    return max((abs(s) for s in data), default=0) / 32768.0


def mic_test(seconds: float = 1.5, rate: int = 16000) -> dict[str, Any]:
    """Record ``seconds`` from the default input and report the peak level.
    The audio is measured and discarded; it is never stored or sent."""
    try:
        pyaudio = _pyaudio()
        pa = pyaudio.PyAudio()
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
    try:
        stream = pa.open(
            format=pyaudio.paInt16, channels=1, rate=rate, input=True,
            frames_per_buffer=1024,
        )  # fmt: skip
        try:
            chunks = [
                stream.read(1024, exception_on_overflow=False)
                for _ in range(max(1, int(rate * seconds / 1024)))
            ]
        finally:
            stream.close()
        return {"ok": True, "peak": round(peak_level(b"".join(chunks)), 3)}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
    finally:
        pa.terminate()


def speaker_test(seconds: float = 0.6, rate: int = 24000) -> dict[str, Any]:
    """Play a short, quiet 440 Hz tone on the default output."""
    try:
        pyaudio = _pyaudio()
        pa = pyaudio.PyAudio()
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
    try:
        count = int(rate * seconds)
        tone = array.array(
            "h",
            (int(6000 * math.sin(2 * math.pi * 440 * n / rate)) for n in range(count)),
        )
        stream = pa.open(format=pyaudio.paInt16, channels=1, rate=rate, output=True)
        try:
            stream.write(tone.tobytes())
        finally:
            stream.close()
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
    finally:
        pa.terminate()


def test_gemini_connection(api_key: str) -> dict[str, Any]:
    """One real models.list request.  The key is never echoed in the result."""
    if not api_key:
        return {"ok": False, "error": "no_key"}
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        next(iter(client.models.list()), None)
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def windows_startup_state() -> str:
    """"registered" | "not registered" | "unavailable" (read-only query)."""
    if os.name != "nt":
        return "unavailable"
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"
        ) as run:
            index = 0
            while True:
                try:
                    name, _value, _kind = winreg.EnumValue(run, index)
                except OSError:
                    return "not registered"
                if name.lower() == "jarvis":
                    return "registered"
                index += 1
    except Exception:
        return "unavailable"
