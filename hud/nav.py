"""Navigation model for the single-window HUD (brief §2).  Tk-free.

``implemented`` is the truth about each page: a menu entry whose page is not
built yet is shown as such (never as an empty fake dashboard).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NavItem:
    key: str
    title: str
    purpose: str
    implemented: bool = False


# Pages that exist today.  Update together with the page builders.
IMPLEMENTED_PAGES = frozenset(
    {
        "command_center", "tasks", "tools", "activity_logs", "ai_core",
        "workspace", "knowledge_base", "memory", "routines", "agents", "settings",
    }
)  # fmt: skip

_ITEMS = (
    ("command_center", "Command Center", "Ana kontrol ve özet"),
    ("ai_core", "AI Core", "Sağlayıcı, model ve API"),
    ("agents", "Agents", "Ajanları yönetme"),
    ("tasks", "Tasks", "Görev kuyruğu ve geçmişi"),
    ("tools", "Tools", "Araç envanteri"),
    ("workspace", "Workspace", "Projeler ve dosyalar"),
    ("knowledge_base", "Knowledge Base", "İndeksli belgeler"),
    ("memory", "Memory", "Global ve proje hafızası"),
    ("routines", "Routines", "Zamanlanmış otomasyon"),
    ("activity_logs", "Activity Logs", "Sistem ve güvenlik kayıtları"),
    ("settings", "Settings", "Tüm yapılandırmalar"),
)

NAV_ITEMS: tuple[NavItem, ...] = tuple(
    NavItem(key, title, purpose, key in IMPLEMENTED_PAGES)
    for key, title, purpose in _ITEMS
)
DEFAULT_PAGE = "command_center"


def item(key: str) -> NavItem | None:
    return next((i for i in NAV_ITEMS if i.key == key), None)
