"""Component-level system status (brief §18).  Tk-free, testable.

The top-bar label is DERIVED from real component states; nothing here can
produce a green "Optimal".  What cannot be verified at run time (microphone
permission, test evidence for the tool registry) stays ``unknown``.

Levels: ok, info, warn, error, unknown.
"""

from __future__ import annotations

from dataclasses import dataclass

LIVE_STATES = ("LISTENING", "SPEAKING", "THINKING")
LOW_DISK_GB = 1.0
_SEVERITY = {"error": 4, "warn": 3, "unknown": 2, "info": 1, "ok": 0}


@dataclass(frozen=True)
class Signals:
    """Raw, real readings (``None`` = could not be read)."""

    ui_state: str | None = None
    api_key_present: bool | None = None
    muted: bool | None = None
    paused: bool | None = None
    workspace_roots: int | None = None
    routines_enabled: bool | None = None
    tools_count: int | None = None
    tools_errors: int = 0
    storage_writable: bool | None = None
    storage_free_gb: float | None = None


@dataclass(frozen=True)
class Component:
    key: str
    label: str
    state: str
    level: str
    detail: str


@dataclass(frozen=True)
class Overall:
    label: str
    level: str
    detail: str


def _runtime(s: Signals) -> Component:
    if s.ui_state in (None, "", "—"):
        return Component(
            "runtime", "JARVIS runtime", "Not verified", "unknown", "Durum okunamadı"
        )
    if s.ui_state == "INITIALISING":
        return Component(
            "runtime", "JARVIS runtime", "Starting", "info", "Başlatılıyor"
        )
    return Component(
        "runtime", "JARVIS runtime", "Running", "ok", "Arayüz ve motor çalışıyor"
    )


def _provider(s: Signals) -> Component:
    label = "AI provider"
    if s.api_key_present is False:
        return Component(
            "provider",
            label,
            "Not configured",
            "warn",
            "Gemini API anahtarı kayıtlı değil",
        )
    if s.ui_state in LIVE_STATES:
        return Component(
            "provider", label, "Connected", "ok", "Gemini Live oturumu açık"
        )
    if s.ui_state == "ERROR":
        return Component("provider", label, "Error", "error", "Gemini bağlantı hatası")
    if s.ui_state == "INITIALISING":
        return Component(
            "provider", label, "Connecting", "info", "Gemini'ye bağlanılıyor"
        )
    return Component(
        "provider", label, "Not verified", "unknown",
        "Anahtar var ama canlı bağlantı doğrulanmadı",
    )  # fmt: skip


def _voice(s: Signals) -> Component:
    note = "Mikrofon/hoparlör izni doğrulanmadı"
    if s.muted:
        return Component(
            "voice", "Voice", "Muted", "warn", "Mikrofon sessize alındı. " + note
        )
    if s.paused:
        return Component(
            "voice", "Voice", "Paused", "warn", "Ses duraklatıldı. " + note
        )
    if s.ui_state == "LISTENING":
        return Component("voice", "Voice", "Listening", "ok", note)
    if s.ui_state in ("SPEAKING", "THINKING"):
        return Component("voice", "Voice", "Ready", "ok", note)
    return Component("voice", "Voice", "Not verified", "unknown", note)


def _workspace(s: Signals) -> Component:
    if s.workspace_roots is None:
        return Component(
            "workspace", "Workspace", "Not verified", "unknown", "Okunamadı"
        )
    if s.workspace_roots <= 0:
        return Component(
            "workspace",
            "Workspace",
            "Not configured",
            "info",
            "Bağlı proje klasörü yok",
        )
    return Component(
        "workspace", "Workspace", "Mounted", "ok", f"{s.workspace_roots} klasör bağlı"
    )


def _scheduler(s: Signals) -> Component:
    if s.routines_enabled is None:
        return Component(
            "scheduler", "Scheduler", "Not verified", "unknown", "Okunamadı"
        )
    if s.routines_enabled:
        return Component(
            "scheduler", "Scheduler", "Enabled", "ok", "Onaylı rutinler çalışır"
        )
    return Component(
        "scheduler", "Scheduler", "Disabled", "info",
        "Rutin zamanlayıcı kapalı (varsayılan); rutinler çalışmaz",
    )  # fmt: skip


def _tools(s: Signals) -> Component:
    label = "Tools registry"
    if s.tools_count is None:
        return Component("tools", label, "Error", "error", "Araç kaydı okunamadı")
    if s.tools_errors:
        return Component(
            "tools",
            label,
            "Error",
            "error",
            f"{s.tools_errors} araç modülü yüklenemedi",
        )
    return Component(
        "tools", label, "Not verified", "unknown",
        f"{s.tools_count} araç yüklü; test kanıtı çalışma zamanında yok",
    )  # fmt: skip


def _storage(s: Signals) -> Component:
    label = "Storage / logs"
    if s.storage_writable is None:
        return Component("storage", label, "Not verified", "unknown", "Okunamadı")
    if not s.storage_writable:
        return Component(
            "storage", label, "Unavailable", "error", "Veri klasörüne yazılamıyor"
        )
    if s.storage_free_gb is not None and s.storage_free_gb < LOW_DISK_GB:
        return Component(
            "storage",
            label,
            "Warning",
            "warn",
            f"Boş alan düşük ({s.storage_free_gb:.1f} GB)",
        )
    return Component("storage", label, "Available", "ok", "Veri klasörü yazılabilir")


def build_components(s: Signals) -> list[Component]:
    return [
        _runtime(s), _provider(s), _voice(s), _workspace(s),
        _scheduler(s), _tools(s), _storage(s),
    ]  # fmt: skip


def overall(items: list[Component]) -> Overall:
    """Worst component decides (brief §18); never an unearned green."""
    if not items:
        return Overall("Not verified", "unknown", "Bileşen verisi yok")
    worst = max(items, key=lambda c: _SEVERITY.get(c.level, 2))
    level = worst.level
    if level == "error":
        return Overall("Attention needed", "error", f"{worst.label}: {worst.state}")
    if level == "warn":
        return Overall("Ready with warnings", "warn", f"{worst.label}: {worst.state}")
    if level == "unknown":
        return Overall("Partially verified", "unknown", f"{worst.label}: {worst.state}")
    return Overall("All systems ready", "ok", "Tüm bileşenler doğrulandı")
