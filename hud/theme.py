"""HUD V2.1 design tokens (brief §1).  Tk-free: plain hex strings.

Brief tokens are exact (dark navy).  ``EDGE``/``MUTED``/``SELECT`` are derived
neutrals the brief does not name.  A light palette exists (Settings >
Appearance > ``hud_theme``); it is chosen ONCE at import, so a change needs a
restart.  Colour semantics: green only for verified success, red only for real
errors/critical/stop, MUTED for unknown / not verified.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

DARK = {
    "BG": "#080E19", "SECONDARY": "#101B2B", "PANEL": "#15243A",
    "PRIMARY": "#1677FF", "ELECTRIC": "#36B9FF", "TURQUOISE": "#36D6D0",
    "SUCCESS": "#35C98A", "WARNING": "#F0B84B", "DANGER": "#F06470",
    "TEXT": "#E7EFFB", "EDGE": "#223A59", "MUTED": "#8096B0", "SELECT": "#1B4F9C",
    "ON_DANGER": "#2A0509", "ON_WARNING": "#1A1200",
}  # fmt: skip
LIGHT = {
    "BG": "#F3F7FC", "SECONDARY": "#E6EEF8", "PANEL": "#FFFFFF",
    "PRIMARY": "#1677FF", "ELECTRIC": "#0B62C4", "TURQUOISE": "#0E8F8A",
    "SUCCESS": "#12804F", "WARNING": "#9A6A00", "DANGER": "#C62839",
    "TEXT": "#0F1B2D", "EDGE": "#C3D2E6", "MUTED": "#52657F", "SELECT": "#CFE2FF",
    "ON_DANGER": "#FFFFFF", "ON_WARNING": "#FFFFFF",
}  # fmt: skip
MODES = ("dark", "light")


def configured_mode() -> str:
    """env JARVIS_HUD_THEME > user config ``hud_theme`` > dark.  Reads only the
    non-secret user config file; any problem falls back to dark."""
    value = os.environ.get("JARVIS_HUD_THEME", "").strip().lower()
    if value not in MODES:
        try:
            base = os.environ.get("APPDATA") or str(Path.home() / ".jarvis")
            path = Path(base) / "JARVIS" / "config.json"
            value = str(json.loads(path.read_text(encoding="utf-8")).get("hud_theme"))
        except (OSError, ValueError, AttributeError):
            value = "dark"
    return value if value in MODES else "dark"


MODE = configured_mode()
_P = LIGHT if MODE == "light" else DARK

BG = _P["BG"]
SECONDARY = _P["SECONDARY"]
PANEL = _P["PANEL"]
PRIMARY = _P["PRIMARY"]
ELECTRIC = _P["ELECTRIC"]
TURQUOISE = _P["TURQUOISE"]
SUCCESS = _P["SUCCESS"]
WARNING = _P["WARNING"]
DANGER = _P["DANGER"]
TEXT = _P["TEXT"]
# derived (not in the brief)
EDGE = _P["EDGE"]
MUTED = _P["MUTED"]
SELECT = _P["SELECT"]
# text drawn ON a filled DANGER / WARNING surface (stop button, approval banner)
ON_DANGER = _P["ON_DANGER"]
ON_WARNING = _P["ON_WARNING"]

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
