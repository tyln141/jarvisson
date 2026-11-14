"""HUD V2.1 phase B: page data, Tk-free.

Every function takes the ``HudViewModel`` and returns plain data built from REAL
sources only.  A source that cannot be read yields ``Unavailable``/``Not
verified`` text, never a made-up number.

Page data shape::

    {"title": str, "intro": str,
     "summary": [(label, value, level)],
     "sections": [{"key", "title", "columns", "rows": [(iid, cells...)], "empty"}],
     "notes": [str]}

``level`` follows ``hud.theme.LEVEL_COLOR`` (ok/info/warn/error/unknown).
"""

from __future__ import annotations

import time
from typing import Any

from core import audit as audit_mod
from core import features
from core.policy import PolicyEngine
from core.redaction import redact

UNAVAILABLE = "Unavailable"
NOT_VERIFIED = "Not verified"


def _page(title: str, intro: str = "") -> dict[str, Any]:
    return {"title": title, "intro": intro, "summary": [], "sections": [], "notes": []}


def _section(
    key: str, title: str, columns: list[str], rows: list[tuple], empty: str
) -> dict:
    return {
        "key": key,
        "title": title,
        "columns": columns,
        "rows": rows,
        "empty": empty,
    }


def _clock(ts: Any) -> str:
    try:
        return time.strftime("%d.%m %H:%M:%S", time.localtime(float(ts)))
    except TypeError, ValueError, OverflowError, OSError:
        return "—"


# ── Tasks ────────────────────────────────────────────────────────────────────
def tasks_data(vm) -> dict[str, Any]:
    page = _page(
        "Tasks", "Görev kuyruğu, çalışan görevler ve geçmiş (iş deposu + orkestratör)."
    )
    try:
        running, queued = vm.active_tasks(), vm.queued_tasks() + vm.recoverable_tasks()
        history = vm.previous_tasks(25)
    except Exception as exc:  # the store is real; if it fails say so
        page["notes"].append(
            f"{UNAVAILABLE}: görev deposu okunamadı ({type(exc).__name__})."
        )
        return page
    page["summary"] = [
        ("Çalışan", str(len(running)), "ok" if running else "info"),
        ("Kuyruk", str(len(queued)), "info"),
        ("Geçmiş (son 25)", str(len(history)), "info"),
    ]
    page["sections"] = [
        _section(
            "running",
            "Running",
            ["Görev", "Durum", "İlerleme", "Lane", "Mesaj"],
            [
                (
                    t["id"],
                    t["goal"][:60],
                    t["status_tr"],
                    f"%{int(t['progress'] * 100)}",
                    t["resource"],
                    t["message"][:60],
                )
                for t in running
            ],
            "Çalışan görev yok.",
        ),
        _section(
            "queue",
            "Queue",
            ["Görev", "Durum", "Öncelik", "Lane"],
            [
                (
                    t["id"],
                    t["goal"][:60],
                    t["status_tr"],
                    str(t.get("priority", "—")),
                    t["resource"],
                )
                for t in queued
            ],
            "Sırada görev yok.",
        ),
        _section(
            "history",
            "History",
            ["Görev", "Durum", "Lane", "Mesaj"],
            [
                (
                    t["id"],
                    t["goal"][:60],
                    t["status_tr"],
                    t["resource"],
                    t["message"][:60],
                )
                for t in history
            ],
            "Geçmiş görev yok.",
        ),
    ]
    page["notes"].append(
        "Öncelik değiştirme ve 'tekrarla' henüz yok (Not implemented)."
    )
    return page


def task_detail_lines(vm, job_id: str) -> list[str]:
    detail = vm.task_detail(job_id)
    if not detail:
        return ["Görev bulunamadı."]
    lines = [
        f"Hedef: {detail['goal']}",
        f"Durum: {detail['status']} ({detail['state']})",
        f"İlerleme: %{int(detail['progress'] * 100)}  "
        f"Adımlar: {detail['steps_done']}/{len(detail['steps'])}",
    ]
    lines += [f"  {s['status']:<10} {s['tool']}" for s in detail["steps"]]
    if detail["error"]:
        lines.append(f"Hata: {detail['error']}")
    return lines


# ── Tools ────────────────────────────────────────────────────────────────────
CATEGORIES = (
    "System Tools", "Desktop Control", "File Management", "Developer Tools",
    "Media Tools", "Knowledge Tools", "Communication", "Social Platforms", "Automation",
)  # fmt: skip

_STATIC_CATEGORY = {
    "get_weather": "System Tools",
    "shell_run": "System Tools",
    "open_app": "System Tools",
    "browser_control": "System Tools", "play_media": "Media Tools",
    "get_calendar_events": "Automation", "add_calendar_event": "Automation",
    "delete_calendar_event": "Automation", "get_reminders": "Automation",
    "add_reminder": "Automation", "send_whatsapp_message": "Communication",
    "save_whatsapp_contact": "Communication",
    "get_youtube_channel_report": "Social Platforms",
    "save_memory": "Knowledge Tools", "delete_memory": "Knowledge Tools",
    "verify_project": "Developer Tools", "analyze_project": "Developer Tools",
    "sys_info": "System Tools", "hardware_inventory": "System Tools",
    "analyze_screen": "Desktop Control", "list_project_files": "File Management",
}  # fmt: skip
_MODULE_CATEGORY = {
    "desktop_tools": "Desktop Control", "dev_tools": "Developer Tools",
    "knowledge_tools": "Knowledge Tools", "feed_tools": "Automation",
    "routine_tools": "Automation",
    "skill_tools": "Automation",
    "briefing_tools": "Automation",
    "local_tools": "System Tools", "status_tools": "System Tools",
    "attachment_tools": "File Management", "agent_tools": "System Tools",
    "platform_tools": "Social Platforms",
}  # fmt: skip
_SOCIAL = ("youtube_", "draft_", "content_calendar", "platform_")
_FILE_PREFIX = ("file_", "workspace_")
_FEATURE_GATED = {"feed_read": "feed_network"}
_NEEDS_YOUTUBE = {"youtube_analytics", "youtube_publish", "get_youtube_channel_report"}


def category_of(name: str, module: str | None) -> str:
    if name in _STATIC_CATEGORY:
        return _STATIC_CATEGORY[name]
    if module == "creator_tools":
        return "Social Platforms" if name.startswith(_SOCIAL) else "Media Tools"
    if module == "system_tools":
        return "File Management" if name.startswith(_FILE_PREFIX) else "System Tools"
    if module in _MODULE_CATEGORY:
        return _MODULE_CATEGORY[module]
    return "Uncategorized"


def _youtube_configured() -> bool | None:
    try:
        from app_config import get_app_config_value

        return bool(
            str(get_app_config_value("youtube_oauth_client_id", "") or "").strip()
        )
    except Exception:
        return None


def tool_status(name: str, risk: str, *, youtube: bool | None) -> tuple[str, str]:
    """(brief status label, level)."""
    gate = _FEATURE_GATED.get(name)
    if gate and not features.is_enabled(gate):
        return f"Disabled ({gate} kapalı)", "warn"
    if name in _NEEDS_YOUTUBE:
        if youtube is None:
            return NOT_VERIFIED, "unknown"
        if not youtube:
            return "Not configured (YouTube OAuth yok)", "info"
    if risk in ("high", "critical"):
        return "Requires Approval", "warn"
    return "Available", "ok"


def tools_data(vm) -> dict[str, Any]:
    page = _page(
        "Tools",
        "Araç envanteri: kayıt defterindeki gerçek araçlar, risk ve onay durumu.",
    )
    try:
        registry = vm.runtime.registry
        names = sorted(registry.names())
    except Exception as exc:
        page["notes"].append(
            f"{UNAVAILABLE}: araç kaydı okunamadı ({type(exc).__name__})."
        )
        return page
    modules = vm.tool_modules()
    youtube = _youtube_configured()
    policy = PolicyEngine()
    last_use: dict[str, dict] = {}
    for row in vm.tool_history(300):
        last_use.setdefault(row["tool"], row)
    rows, by_risk = [], {}
    for name in names:
        spec = registry.get(name)
        by_risk[spec.risk_level] = by_risk.get(spec.risk_level, 0) + 1
        status, _ = tool_status(name, spec.risk_level, youtube=youtube)
        ask = policy.evaluate(spec, {}).action == "confirm"
        used = last_use.get(name)
        rows.append(
            (
                name,
                name,
                category_of(name, modules.get(name)),
                spec.risk_level,
                status,
                "evet" if ask else "hayır",
                "taint" if spec.taints_context else "",
                _clock(used["finished"] or used["created"]) if used else "—",
                (used.get("error") or "")[:40]
                if used and used["status"] == "failed"
                else "",
            )
        )
    rows.sort(key=lambda r: (r[2], r[1]))
    page["summary"] = [("Toplam araç", str(len(names)), "info")] + [
        (f"risk: {k}", str(v), "warn" if k in ("high", "critical") else "info")
        for k, v in sorted(by_risk.items())
    ]
    page["sections"] = [
        _section(
            "tools",
            "Registry",
            [
                "Ad",
                "Kategori",
                "Risk",
                "Durum",
                "Onay (varsayılan arg.)",
                "Taint",
                "Son kullanım",
                "Son hata",
            ],
            [(r[0], *r[1:]) for r in rows],
            "Kayıtlı araç yok.",
        )
    ]
    uncategorized = [r[1] for r in rows if r[2] == "Uncategorized"]
    if uncategorized:
        page["notes"].append("Kategorisiz araçlar: " + ", ".join(uncategorized))
    errors = vm.tool_load_error_names()
    if errors:
        page["notes"].append("Yüklenemeyen araç modülleri: " + ", ".join(errors))
    page["notes"].append(
        "Test kanıtı çalışma zamanında okunamaz → Not verified (testler: python -m "
        "unittest)."
    )
    page["notes"].append(
        "Araç çalıştırma bu sayfadan yapılmaz; riskli çalıştırma onay akışından geçer."
    )
    return page


# ── Activity Logs ────────────────────────────────────────────────────────────
LOG_EVENTS = ("", "policy", "approval", "tool_start", "tool_end", "tool_rejected",
              "untrusted_input", "grant_used", "grants_revoked")  # fmt: skip
LOG_RISKS = ("", "read", "write", "high", "critical")


def logs_data(
    vm, *, event: str = "", tool: str = "", risk: str = "", limit: int = 200
) -> dict[str, Any]:
    page = _page(
        "Activity Logs",
        "Denetim (audit) kayıtları. Argümanlar ve özel içerik gösterilmez.",
    )
    directory = vm.audit_dir()
    if directory is None:
        page["notes"].append(f"{UNAVAILABLE}: denetim klasörü bilinmiyor.")
        return page
    rows = audit_mod.read_events(
        directory,
        limit=limit,
        event=event or None,
        tool=tool or None,
        risk=risk or None,
    )
    approvals = [r for r in rows if r.get("event") == "approval"]
    page["summary"] = [
        ("Kayıt (gösterilen)", str(len(rows)), "info"),
        ("Onay kararı", str(len(approvals)), "info"),
        (
            "Reddedilen/süresi dolan",
            str(sum(1 for r in approvals if r.get("approved") is False)),
            "warn",
        ),
    ]
    table = []
    for index, r in enumerate(rows):
        detail = r.get("reason", "")
        if r.get("event") == "approval":
            detail = f"{r.get('outcome') or 'outcome yok'}"
        table.append(
            (
                str(index),
                _clock(r.get("ts")),
                r.get("event", ""),
                r.get("tool", ""),
                r.get("risk", ""),
                r.get("action")
                or (
                    "onaylandı"
                    if r.get("approved")
                    else "reddedildi"
                    if r.get("approved") is False
                    else ""
                ),
                str(detail)[:80],
            )
        )
    page["sections"] = [
        _section(
            "logs",
            "Audit",
            ["Zaman", "Olay", "Araç", "Risk", "Karar", "Neden/outcome"],
            table,
            "Bu filtreyle kayıt yok.",
        )
    ]
    page["notes"].append(
        "Yalnızca son 2 günlük dosya okunur. Tarih filtresi henüz yok (Not "
        "implemented)."
    )
    return page


# ── AI Core ──────────────────────────────────────────────────────────────────
def ai_core_data(vm) -> dict[str, Any]:
    from core.providers import KNOWN_PROVIDERS

    page = _page(
        "AI Core", "Sağlayıcı, model ve bütçe. Anahtar değeri asla gösterilmez."
    )
    try:
        from app_config import has_gemini_api_key

        key = has_gemini_api_key()
    except Exception:
        key = None
    conn = vm.connection()
    key_text = {True: "kayıtlı", False: "yok", None: NOT_VERIFIED}[key]
    page["summary"] = [
        ("Aktif sağlayıcı", "Gemini", "ok" if key else "warn"),
        (
            "API anahtarı",
            key_text,
            "ok" if key else ("unknown" if key is None else "warn"),
        ),
        ("Bağlantı", conn["label"] + " (canlı doğrulama yok)", "unknown"),
    ]
    rows = []
    for p in KNOWN_PROVIDERS:
        if p.implemented:
            state = "Implemented"
        else:
            state = "Not implemented"
        rows.append(
            (p.name, p.name, state, "harici" if p.external else "yerel", p.note)
        )
    page["sections"].append(
        _section(
            "providers",
            "Providers",
            ["Sağlayıcı", "Durum", "Tür", "Not"],
            [(r[0], *r[1:]) for r in rows],
            "—",
        )
    )
    try:
        models = vm.runtime.llm.router.models
        mrows = [(tier, tier, name) for tier, name in models.items()]
    except Exception:
        mrows = []
    page["sections"].append(
        _section(
            "models",
            "Models (metin/plan katmanları)",
            ["Katman", "Model"],
            [(r[0], *r[1:]) for r in mrows],
            f"{UNAVAILABLE}: model listesi okunamadı.",
        )
    )
    try:
        budget = vm.runtime.budget.status()
        page["sections"].append(
            _section(
                "budget",
                "Usage & Budget (token, tahmini)",
                ["Ölçüm", "Değer"],
                [
                    (
                        "d",
                        "Günlük",
                        f"{budget['daily_used']} / {budget['daily_limit']}",
                    ),
                    (
                        "m",
                        "Aylık",
                        f"{budget['monthly_used']} / {budget['monthly_limit']}",
                    ),
                    ("r", "Oran", f"%{int(budget['ratio'] * 100)} ({budget['level']})"),
                ],
                "—",
            )
        )
    except Exception:
        page["notes"].append(f"{UNAVAILABLE}: bütçe okunamadı.")
    live = vm.live_usage_status()
    page["notes"].append(live["text"])
    page["notes"].append(
        "Maliyet tahmini ve istek/hata sayısı: Data unavailable (izlenmiyor)."
    )
    page["notes"].append(
        "Bağlantı testi gerçek API çağrısıdır → ayrı onay gerekir; bu sayfadan "
        "çalıştırılmaz."
    )
    page["notes"].append(
        "Anahtar ekleme/değiştirme/silme Settings sayfasında olacak (Aşama C)."
    )
    return page


# ── Workspace ────────────────────────────────────────────────────────────────
def workspace_data(vm) -> dict[str, Any]:
    page = _page(
        "Workspace", "Bağlı proje klasörleri, aktif proje ve eklenen dosyalar."
    )
    proj = vm.projects()
    page["summary"] = [
        ("Aktif proje", str(proj["active"]), "info"),
        (
            "Bağlı klasör",
            str(len(proj["workspaces"])),
            "ok" if proj["workspaces"] else "info",
        ),
    ]
    page["sections"].append(
        _section(
            "roots",
            "Bağlı klasörler",
            ["Klasör"],
            [(w, w) for w in proj["workspaces"]],
            "Bağlı klasör yok. 'Proje bağla' ile ekleyin (geniş klasörler onay ister).",
        )
    )
    listing, note = vm.workspace_listing(40)
    page["sections"].append(
        _section(
            "files",
            "Aktif klasör içeriği",
            ["Girdi"],
            [(f"f{i}", name) for i, name in enumerate(listing)],
            note or "Klasör boş.",
        )
    )
    atts = vm.attachment_rows()
    page["sections"].append(
        _section(
            "attachments",
            "Eklenen dosyalar (okuma kayıtları)",
            ["Ad", "Tür", "Boyut", "Not"],
            [
                (a["id"], a["name"], a["kind"], f"{a['size']} B", a["note"][:60])
                for a in atts
            ],
            "Gönderilmiş ekli dosya yok.",
        )
    )
    page["notes"].append(
        "Hassas dosyalar (.env, anahtar, sertifika) ve çalışma alanı dışı yollar "
        "reddedilir."
    )
    return page


# ── Knowledge Base ───────────────────────────────────────────────────────────
def knowledge_data(vm) -> dict[str, Any]:
    page = _page(
        "Knowledge Base", "Proje bilgi tabanı (indeksli dosya/parça sayıları)."
    )
    rows = vm.knowledge_rows()
    if rows is None:
        page["notes"].append(f"{UNAVAILABLE}: bilgi tabanı açılamadı.")
        return page
    total_files = sum(r["files"] for r in rows)
    page["summary"] = [
        ("İndeksli dosya", str(total_files), "ok" if total_files else "info"),
        ("Kapsam", str(len(rows)), "info"),
    ]
    page["sections"].append(
        _section(
            "scopes",
            "Kapsamlar",
            ["Kapsam", "Dosya", "Parça"],
            [(r["scope"], r["scope"], str(r["files"]), str(r["chunks"])) for r in rows],
            "Kapsam yok.",
        )
    )
    page["notes"].append(
        "İndeksleme/yeniden indeksleme sohbetten kb_index aracıyla yapılır (bu sayfada "
        "düğme yok: Not implemented)."
    )
    page["notes"].append(
        "Son indeks zamanı ve hata durumu kayıtlı değil → Data unavailable."
    )
    return page


# ── Memory ───────────────────────────────────────────────────────────────────
def memory_data(vm, query: str = "") -> dict[str, Any]:
    page = _page(
        "Memory",
        "Global ve aktif proje hafızası. Onay bekleyen kayıtlar güvenilmez sayılır.",
    )
    try:
        items, pending = vm.memory_items(query, 40), vm.memory_pending(40)
    except Exception as exc:
        page["notes"].append(f"{UNAVAILABLE}: hafıza okunamadı ({type(exc).__name__}).")
        return page

    def row(m: dict, tag: str) -> tuple:
        return (
            f"{m['scope']}\t{m['key']}",
            m["scope"],
            m["key"],
            redact(str(m["value"]), max_str=70),
            tag,
        )

    page["summary"] = [
        ("Kayıt", str(len(items)), "info"),
        ("Onay bekleyen", str(len(pending)), "warn" if pending else "info"),
    ]
    page["sections"] = [
        _section(
            "pending",
            "Onay bekleyen",
            ["Kapsam", "Anahtar", "Değer", "Durum"],
            [row(m, "güvenilmez") for m in pending],
            "Onay bekleyen kayıt yok.",
        ),
        _section(
            "items",
            "Kayıtlar" + (f" — arama: {query}" if query else ""),
            ["Kapsam", "Anahtar", "Değer", "Durum"],
            [row(m, "güvenilir" if m["trusted"] else "güvenilmez") for m in items],
            "Kayıt yok.",
        ),
    ]
    page["notes"].append(
        "API anahtarı, parola ve sır benzeri değerler hafızaya yazılmaz; gösterimde "
        "maskelenir."
    )
    return page


# ── Routines ─────────────────────────────────────────────────────────────────
def routines_data(vm) -> dict[str, Any]:
    page = _page(
        "Routines",
        "Önerilen ve onaylı rutinler. Önerilen rutin çalışan rutin değildir.",
    )
    enabled = features.is_enabled("routines")
    page["summary"] = [
        (
            "Scheduler",
            "Enabled" if enabled else "Disabled (zamanlayıcı kapalı)",
            "ok" if enabled else "warn",
        )
    ]
    items = vm.routines()
    rows = []
    for r in items:
        if r["state"] != "approved":
            nxt = "—"
        elif not enabled:
            nxt = "Scheduler unavailable"
        else:
            nxt = (
                _clock(r.get("last_run") or 0)
                if r.get("last_run")
                else "ilk çalışma bekleniyor"
            )
        rows.append(
            (
                r["id"],
                r["name"],
                r["state"],
                f"her {r['every_minutes']} dk",
                f"{r['max_runs_per_day']}/gün",
                ", ".join(r["tools"])[:50],
                r["last_status"] or "—",
                nxt,
            )
        )
    page["sections"] = [
        _section(
            "routines",
            "Rutinler",
            [
                "Ad",
                "Durum",
                "Aralık",
                "Limit",
                "Adımlar",
                "Son durum",
                "Sonraki/Son çalışma",
            ],
            rows,
            "Kayıtlı rutin yok.",
        )
    ]
    if not enabled:
        page["notes"].append(
            "Zamanlayıcı kapalı: onaylı rutinler de ÇALIŞMAZ. Açmak için "
            "JARVIS_FEATURE_ROUTINES=1."
        )
    page["notes"].append(
        "Takvim görünümü ve çalışma geçmişi tablosu henüz yok (Not implemented)."
    )
    return page


# ── Agents ───────────────────────────────────────────────────────────────────
def agents_data(vm) -> dict[str, Any]:
    page = _page(
        "Agents",
        "JARVIS'te ayrı bir 'ajan' mimarisi yok: görevler iş lane'lerinde çalışır. "
        "Aşağıdaki lane'ler gerçektir; kayıtlı ajan olursa ayrıca listelenir.",
    )
    lanes = vm.lane_rows()
    registered = vm.registered_agents()
    page["summary"] = [
        (
            "Kayıtlı ajan",
            str(len(registered)) if registered else "0 (Not configured)",
            "info",
        ),
        ("Lane", str(len(lanes)), "info"),
    ]
    page["sections"] = [
        _section(
            "lanes",
            "Job lanes",
            ["Lane", "Eşzamanlı limit", "Çalışan", "Sırada"],
            [
                (
                    r["lane"],
                    r["lane"],
                    str(r["limit"]),
                    str(r["running"]),
                    str(r["queued"]),
                )
                for r in lanes
            ],
            f"{UNAVAILABLE}: lane bilgisi okunamadı.",
        ),
        _section(
            "agents",
            "Kayıtlı ajanlar",
            ["Ad", "Durum", "Görev"],
            [(a["name"], a["name"], a["state"], a["task"]) for a in registered],
            "Not configured — kayıtlı ajan yok.",
        ),
    ]
    page["notes"].append(
        "Ajan kartı/sayacı uydurulmaz. Ajan eklendiğinde runtime.agents üzerinden "
        "listelenir."
    )
    return page


PAGE_DATA = {
    "tasks": tasks_data,
    "tools": tools_data,
    "activity_logs": logs_data,
    "ai_core": ai_core_data,
    "workspace": workspace_data,
    "knowledge_base": knowledge_data,
    "memory": memory_data,
    "routines": routines_data,
    "agents": agents_data,
}
