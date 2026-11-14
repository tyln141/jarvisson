"""HUD V2.1 design tokens (brief §1).  Tk-free: plain hex strings.

Brief tokens are exact.  ``EDGE``/``MUTED``/``SELECT`` are derived neutrals the
brief does not name (1 px border, secondary text, selection fill).
Colour semantics: green only for verified success, red only for real
errors/critical/stop, MUTED for unknown / not verified.
"""

from __future__ import annotations

BG = "#080E19"
SECONDARY = "#101B2B"
PANEL = "#15243A"
PRIMARY = "#1677FF"
ELECTRIC = "#36B9FF"
TURQUOISE = "#36D6D0"
SUCCESS = "#35C98A"
WARNING = "#F0B84B"
DANGER = "#F06470"
TEXT = "#E7EFFB"
# derived (not in the brief)
EDGE = "#223A59"
MUTED = "#8096B0"
SELECT = "#1B4F9C"

TOKENS = (
    "BG", "SECONDARY", "PANEL", "PRIMARY", "ELECTRIC", "TURQUOISE",
    "SUCCESS", "WARNING", "DANGER", "TEXT", "EDGE", "MUTED", "SELECT",
)  # fmt: skip

LEVEL_COLOR = {
    "ok": SUCCESS,
    "info": ELECTRIC,
    "warn": WARNING,
    "error": DANGER,
    "unknown": MUTED,
}

FONT = "Segoe UI"
FONT_MONO = "Consolas"
