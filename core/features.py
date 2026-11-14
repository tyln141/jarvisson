"""Feature flags — rollback levers.

Precedence: environment (``JARVIS_FEATURE_<NAME>=0|1``) > user config
``features`` object > built-in default.  The language model has no tool that
can change either source.
"""

from __future__ import annotations

import os
from typing import Callable

DEFAULTS: dict[str, bool] = {
    "policy_enforce": True,
    "audit_log": True,
    "live_resumption": True,   # session resumption + context compression (auto-disabled if the server rejects them)
    "strict_writes": False,    # plan-faithful L1: every write asks (L2 grants can pre-approve covered writes)
    "feed_network": False,     # external feeds may use the network (needs separate approval; NOT VERIFIED)
    "routines": False,         # L3 routine scheduler (only approved routines ever run); off by default
    "dev_self_modify": False,  # allow dev_patch to edit JARVIS's own source (off by default)
    "control_center": True,    # companion HUD window (left/right panels, workspace, bottom bar)
    "live_usage": True,        # Live token observation ledger only (NOT counted against budgets); 0 disables
    # Pause stops the mic stream (device released); 0 keeps it open (old behaviour).
    "mic_release_on_pause": True,
    "async_tools": True,     # tool calls run in the background; set 0 for the old sequential behaviour
}

_FALSE = {"0", "false", "off", "no", "hayir", "hayır"}
_TRUE = {"1", "true", "on", "yes", "evet"}


def _config_features() -> dict:
    try:
        from app_config import get_app_config_value

        value = get_app_config_value("features", {})
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def source(name: str, *, config_reader: Callable[[], dict] | None = None) -> str:
    """Where ``is_enabled(name)`` gets its answer: "env", "config" or "default"."""
    env_value = os.environ.get(f"JARVIS_FEATURE_{name.upper()}", "").strip().lower()
    if env_value in _FALSE or env_value in _TRUE:
        return "env"
    if isinstance((config_reader or _config_features)().get(name), bool):
        return "config"
    return "default"


def is_enabled(name: str, *, config_reader: Callable[[], dict] | None = None) -> bool:
    env_value = os.environ.get(f"JARVIS_FEATURE_{name.upper()}", "").strip().lower()
    if env_value in _FALSE:
        return False
    if env_value in _TRUE:
        return True
    configured = (config_reader or _config_features)().get(name)
    if isinstance(configured, bool):
        return configured
    return DEFAULTS.get(name, False)
