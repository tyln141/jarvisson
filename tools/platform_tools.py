"""Platform status (read-only). There is deliberately no publish tool until a real connector is approved."""

from __future__ import annotations

from core.dynamic_tools import ToolDef, object_schema
from engines.creator.platforms import platform_status as _status


def platform_status(args: dict) -> str:
    return _status()


TOOLS = [
    ToolDef("platform_status", "Sosyal platform bağlayıcılarının durumu (YouTube, X, LinkedIn, Instagram, TikTok). "
            "Yayın yapmaz.", object_schema(), platform_status, risk="read", timeout_s=5),
]
