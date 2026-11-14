"""Accurate, model-visible status of optional (default-off) features.

The language model must never promise a feature that is switched off.  This
module is the single source for the wording; it only reports flags (no paths,
no secrets) and has no way to change them.
"""

from __future__ import annotations

from . import features

# flag -> (label, what works while it is closed)
CAPABILITIES: dict[str, tuple[str, str]] = {
    "routines": (
        "Rutin zamanlayıcı",
        "rutinler önerilebilir/listelenebilir ve kullanıcı HUD'dan onaylayabilir "
        "ama zamanlayıcı kapalı olduğu için hiçbiri otomatik çalışmaz",
    ),
    "feed_network": (
        "Dış besleme ağ erişimi",
        "kaynak önerilebilir ve listelenebilir ama beslemeler okunamaz "
        "(ağ erişimi yok)",
    ),
    "dev_self_modify": (
        "JARVIS kendi kaynak kodunu yamalama",
        "dev_patch yalnızca bağlı çalışma alanı dosyalarını değiştirir; "
        "JARVIS'in kendi kodu değiştirilemez",
    ),
}


def closed_note(name: str) -> str:
    """One-sentence warning while ``name`` is off; empty when on or unknown."""
    entry = CAPABILITIES.get(name)
    if entry is None or features.is_enabled(name):
        return ""
    label, limits = entry
    return f"{label} KAPALI ({name}): {limits}. Çalıştığını vaat etme."


def summary() -> str:
    lines = []
    for name, (label, limits) in CAPABILITIES.items():
        if features.is_enabled(name):
            lines.append(f"- {name}: AÇIK — {label}")
        else:
            lines.append(f"- {name}: KAPALI — {label}; {limits}")
    lines.append(
        "Kapalı bir özelliği ayarı sen açamazsın; kullanıcıya bunu bildir, "
        "çalışıyormuş gibi davranma."
    )
    return "\n".join(lines)
