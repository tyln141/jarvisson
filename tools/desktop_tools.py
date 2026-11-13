"""Desktop application tools (Phase 5): installed video/photo editors.

Read-only: these tools only look at what is installed. Launching and controlling the
programs lives in later, approval-gated tools.
"""

from __future__ import annotations

from functools import lru_cache

from core.dynamic_tools import ToolDef, object_schema
from engines.desktop.apps import CATEGORY_TR, AppRegistry

STR = {"type": "STRING"}
BOOL = {"type": "BOOLEAN"}


@lru_cache(maxsize=1)
def _registry() -> AppRegistry:
    from core.jobs import default_data_dir
    return AppRegistry(cache_path=default_data_dir() / "editing_apps.json")


def _preferred() -> list[str]:
    try:
        from app_config import get_app_config_value
        value = get_app_config_value("preferred_editors", [])
        return [str(v) for v in value] if isinstance(value, list) else []
    except Exception:
        return []


def _cached_or_scan(registry):
    """Apps from memory, else from the cache file, else a fresh (read-only) scan."""
    return registry.apps() or registry.load() or registry.scan()


def list_editing_apps(args: dict) -> str:
    registry = _registry()
    try:
        apps = registry.scan() if args.get("refresh") else _cached_or_scan(registry)
    except Exception as exc:
        return f"Hata: Uygulama taraması başarısız ({type(exc).__name__})."
    if not apps:
        return "\n".join(registry.explain_missing(c) for c in ("video", "photo"))
    return "Kurulu düzenleme programları:\n" + "\n".join(f"  {a.describe()}" for a in apps)


def pick_editing_app(args: dict) -> str:
    category = str(args.get("category", "")).strip().lower()
    if category not in CATEGORY_TR:
        return "Hata: category 'video' veya 'photo' olmalı."
    registry = _registry()
    try:
        _cached_or_scan(registry)
    except Exception as exc:
        return f"Hata: Uygulama taraması başarısız ({type(exc).__name__})."
    best = registry.pick(category, prefer=_preferred(), task=str(args.get("task", "")))
    if best is None:
        return registry.explain_missing(category)
    others = [a for a in registry.apps(category) if a.key != best.key]
    text = f"Önerilen: {best.describe()}"
    if others:
        text += "\nAlternatif: " + "; ".join(a.name for a in others)
    return text


TOOLS = [
    ToolDef("list_editing_apps",
            "Bilgisayarda kurulu video ve fotoğraf düzenleme programlarını (Premiere, DaVinci Resolve, "
            "Photoshop, GIMP vb.) sürümleriyle listeler. refresh=true yeniden tarar. Hiçbir şey açmaz.",
            object_schema({"refresh": BOOL}), list_editing_apps, risk="read", timeout_s=30),
    ToolDef("pick_editing_app",
            "Bir iş için kurulu en uygun düzenleme programını seçer. category: video veya photo; "
            "task: yapılacak işin kısa tarifi.",
            object_schema({"category": STR, "task": STR}, ["category"]), pick_editing_app, risk="read",
            timeout_s=30),
]
