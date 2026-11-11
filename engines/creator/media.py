"""ffmpeg command builders (argv lists, never a shell) and a cancellable runner.

Every path is validated: it must not start with '-' (option injection) and
must not contain NULs.  ffmpeg itself is an optional dependency.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from actions.proc import ProcResult, run_cancellable


class MediaError(ValueError):
    pass


def find_ffmpeg() -> str | None:
    override = os.environ.get("JARVIS_FFMPEG", "").strip()
    if override and Path(override).is_file():
        return override
    return shutil.which("ffmpeg")


def _p(path) -> str:
    text = str(path)
    if not text or "\0" in text or text.startswith("-"):
        raise MediaError(f"Geçersiz yol: {text[:40]!r}")
    return text


def _t(value: float) -> str:
    if value < 0:
        raise MediaError("Zaman negatif olamaz.")
    return f"{value:.3f}"


def cut_cmd(ffmpeg: str, src, start: float, end: float, out, *, reencode: bool = True) -> list[str]:
    if end <= start:
        raise MediaError("Bitiş, başlangıçtan büyük olmalı.")
    codec = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac"] if reencode else ["-c", "copy"]
    return [ffmpeg, "-y", "-hide_banner", "-ss", _t(start), "-to", _t(end), "-i", _p(src), *codec, _p(out)]


def concat_cmd(ffmpeg: str, list_file, out) -> list[str]:
    return [ffmpeg, "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", _p(list_file), "-c", "copy", _p(out)]


def concat_list_text(files) -> str:
    lines = []
    for f in files:
        escaped = str(Path(f).resolve()).replace("\\", "/").replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    return "\n".join(lines) + "\n"


def extract_audio_cmd(ffmpeg: str, src, out) -> list[str]:
    return [ffmpeg, "-y", "-hide_banner", "-i", _p(src), "-vn", "-ac", "1", "-ar", "16000", _p(out)]


def frame_cmd(ffmpeg: str, src, at: float, out) -> list[str]:
    return [ffmpeg, "-y", "-hide_banner", "-ss", _t(at), "-i", _p(src), "-frames:v", "1", "-q:v", "2", _p(out)]


def vertical_cmd(ffmpeg: str, src, out) -> list[str]:
    """9:16 (1080x1920, SAR 1:1) center crop for Shorts/Reels/TikTok.

    Scale to *cover* the target first, then crop: valid for any source shape
    (wide, 9:16, or narrower than 9:16)."""
    vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"
    return [ffmpeg, "-y", "-hide_banner", "-i", _p(src), "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", _p(out)]


def silence_detect_cmd(ffmpeg: str, src, noise_db: int = -35, min_s: float = 0.6) -> list[str]:
    return [ffmpeg, "-hide_banner", "-i", _p(src), "-af", f"silencedetect=noise={int(noise_db)}dB:d={min_s}",
            "-f", "null", "-"]


_SIL = re.compile(r"silence_(start|end): (-?[0-9.]+)")


def parse_silences(stderr: str) -> list[tuple[float, float]]:
    spans, start = [], None
    for kind, value in _SIL.findall(stderr or ""):
        if kind == "start":
            start = max(0.0, float(value))
        elif start is not None:
            spans.append((start, float(value)))
            start = None
    return spans


def run(cmd: list[str], timeout: float = 1800) -> ProcResult:
    return run_cancellable(cmd, timeout=timeout)
