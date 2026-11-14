"""Ctrl+K global search model (HUD V2.1 phase E).  Tk-free.

Indexes only things that exist: navigation pages, Settings fields and the
registered tools.  A result carries the action the HUD should take.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from . import nav, settings_model


@dataclass(frozen=True)
class Hit:
    kind: str  # page | setting | tool
    label: str
    hint: str
    target: str  # page key | settings section | tool name
    extra: str = ""  # setting key for kind == "setting"


def _fold(text: str) -> str:
    table = str.maketrans("İIıÇçĞğÖöŞşÜü", "iiiccggoossuu")
    return text.translate(table).lower()


def build_index(tool_names: Iterable[str] = ()) -> list[Hit]:
    hits = [Hit("page", i.title, i.purpose, i.key) for i in nav.NAV_ITEMS]
    titles = dict(settings_model.SECTIONS)
    for f in settings_model.FIELDS:
        hits.append(
            Hit("setting", f.label, "Settings › " + titles[f.section], f.section, f.key)
        )
    hits.extend(Hit("tool", n, "Tools", "tools", n) for n in sorted(tool_names))
    return hits


def search(index: list[Hit], query: str, limit: int = 12) -> list[Hit]:
    """Every whitespace-separated term must occur; label matches rank first."""
    terms = _fold(query).split()
    if not terms:
        return []
    scored: list[tuple[int, int, Hit]] = []
    for position, hit in enumerate(index):
        label, hint = _fold(hit.label), _fold(hit.hint + " " + hit.extra)
        if not all(t in label or t in hint for t in terms):
            continue
        rank = 0 if all(t in label for t in terms) else 1
        if label.startswith(terms[0]):
            rank -= 1
        scored.append((rank, position, hit))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [h for _r, _p, h in scored[:limit]]
