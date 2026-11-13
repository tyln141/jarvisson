"""Executive briefing tool (read-only, local data)."""

from __future__ import annotations

from core import runtime
from core.briefing import compose, runtime_providers
from core.dynamic_tools import ToolDef, object_schema


def executive_briefing(args: dict) -> str:
    try:
        return compose(runtime_providers(runtime.get())).render()
    except Exception as exc:
        return f"Hata: Özet hazırlanamadı ({type(exc).__name__})."


TOOLS = [
    ToolDef("executive_briefing", "Yönetici özeti: görevler (son 24 saat, çalışan, sıradaki, yarım kalan), bütçe, "
            "onay bekleyen hafıza/skill. Yalnızca yerel veri; hiçbir şey çalıştırmaz.",
            object_schema(), executive_briefing, risk="read", timeout_s=15),
]
