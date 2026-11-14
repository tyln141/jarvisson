"""Read-only status tool: which optional features are really available."""

from __future__ import annotations

from core import feature_status
from core.dynamic_tools import ToolDef, object_schema


def feature_status_tool(args: dict) -> str:
    return feature_status.summary()


TOOLS = [
    ToolDef(
        "feature_status",
        "Kapalı/açık isteğe bağlı özelliklerin (rutin zamanlayıcı, dış besleme ağı, "
        "kendi kodunu yamalama) gerçek durumunu söyler. "
        "Bir özelliği vaat etmeden önce çağır.",
        object_schema(),
        feature_status_tool,
        risk="read",
        timeout_s=5,
    ),
]
