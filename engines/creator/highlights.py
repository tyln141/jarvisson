"""Highlight scoring and subtitle (SRT) helpers.

Pure functions over transcript segments, so they work with any transcriber's
output (and are testable with synthetic data).
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    text: str
    energy: float = 0.0  # 0..1 loudness/engagement estimate; 0 if unknown

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class Highlight:
    start: float
    end: float
    score: float
    text: str


def _norm(text: str) -> str:
    return text.casefold().replace("ı", "i")


def score_segment(seg: Segment, keywords: list[str] | None = None) -> float:
    words = re.findall(r"\w+", seg.text)
    pace = min(1.0, (len(words) / seg.duration) / 4.0) if seg.duration > 0 else 0.0  # ~4 words/s = lively
    hay = _norm(seg.text)
    kw = sum(1 for k in (keywords or []) if k.strip() and _norm(k) in hay)
    kw_score = min(1.0, kw / 2)
    excl = min(1.0, (seg.text.count("!") + seg.text.count("?")) / 3)
    return round(0.4 * max(0.0, min(1.0, seg.energy)) + 0.25 * kw_score + 0.2 * pace + 0.15 * excl, 4)


def pick_highlights(segments: list[Segment], count: int = 3, *, min_len: float = 15, max_len: float = 60,
                    keywords: list[str] | None = None) -> list[Highlight]:
    """Greedy: grow a window around the best-scoring segments until min_len, never exceed max_len,
    never overlap an already chosen highlight."""
    ordered = sorted(segments, key=lambda s: s.start)
    scores = [score_segment(s, keywords) for s in ordered]
    taken: list[tuple[float, float]] = []
    picks: list[Highlight] = []
    for idx in sorted(range(len(ordered)), key=lambda i: scores[i], reverse=True):
        if len(picks) >= count:
            break
        lo = hi = idx
        start, end = ordered[idx].start, ordered[idx].end
        while end - start < min_len and (lo > 0 or hi < len(ordered) - 1):
            left = scores[lo - 1] if lo > 0 else -1
            right = scores[hi + 1] if hi < len(ordered) - 1 else -1
            if right >= left and hi < len(ordered) - 1 and ordered[hi + 1].end - start <= max_len:
                hi += 1
                end = ordered[hi].end
            elif lo > 0 and end - ordered[lo - 1].start <= max_len:
                lo -= 1
                start = ordered[lo].start
            else:
                break
        if end - start > max_len:
            end = start + max_len
        if any(start < b and a < end for a, b in taken):
            continue
        taken.append((start, end))
        window = ordered[lo:hi + 1]
        picks.append(Highlight(start, end, round(sum(scores[lo:hi + 1]) / len(window), 4),
                               " ".join(s.text for s in window)[:300]))
    return sorted(picks, key=lambda h: h.start)


def srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def to_srt(segments: list[Segment]) -> str:
    blocks = [f"{i}\n{srt_time(s.start)} --> {srt_time(s.end)}\n{s.text.strip()}\n" for i, s in enumerate(segments, 1)]
    return "\n".join(blocks)


_TIME = r"(\d+):(\d{2}):(\d{2})[,.](\d{3})"
_BLOCK = re.compile(rf"{_TIME}\s*-->\s*{_TIME}\s*\n(.*?)(?:\n\s*\n|\Z)", re.S)


def parse_srt(text: str) -> list[Segment]:
    def secs(h, m, s, ms):
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    out = []
    for match in _BLOCK.finditer((text or "").replace("\r\n", "\n")):
        g = match.groups()
        body = " ".join(line.strip() for line in g[8].strip().splitlines())
        out.append(Segment(secs(*g[0:4]), secs(*g[4:8]), body))
    return out
