"""Desktop application tools (Phase 5): installed video/photo editors.

Read-only: these tools only look at what is installed. Launching and controlling the
programs lives in later, approval-gated tools.
"""

from __future__ import annotations

import threading
import time
from functools import lru_cache

from core.dynamic_tools import ToolDef, object_schema
from pathlib import Path

from engines.desktop import checks, fileguard
from engines.desktop.apps import CATEGORY_TR, AppRegistry
from engines.desktop.workflows import plan_workflow
from engines.desktop.control import Action, DesktopController, PyAutoGuiBackend, RunResult, real_launch

STR = {"type": "STRING"}
BOOL = {"type": "BOOLEAN"}
INT = {"type": "INTEGER"}
_CANCEL = threading.Event()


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


class _NoInput:
    """Dry-run placeholder: any real input attempt is a bug."""

    def click(self, x, y):
        raise RuntimeError("dry-run")

    def type_text(self, text):
        raise RuntimeError("dry-run")

    def hotkey(self, *keys):
        raise RuntimeError("dry-run")


def _controller(dry_run: bool) -> DesktopController:
    from engines.system.windows import focus_window, list_windows
    backend = _NoInput() if dry_run else PyAutoGuiBackend()
    return DesktopController(
        _registry(), backend, list_windows=list_windows, launch=real_launch,
        focus=focus_window, cancel=_CANCEL, dry_run=dry_run)


def _report(res: RunResult) -> str:
    head = {"completed": "Tamamlandı", "dry_run": "Deneme (dry-run): hiçbir şey yapılmadı",
            "stopped": "Durduruldu", "cancelled": "İptal edildi"}.get(res.status, res.status)
    lines = [f"{head}. {res.reason}".strip(), f"Yapılan eylem: {res.done}"]
    lines += [f"  - {e['kind']}: {e['status']} {e['detail']}".rstrip() for e in res.journal[-20:]]
    return "\n".join(lines)


def desktop_launch_app(args: dict) -> str:
    dry = args.get("dry_run", True) is not False
    _CANCEL.clear()
    try:
        return _report(_controller(dry).launch(str(args.get("app", ""))))
    except Exception as exc:
        return f"Hata: Başlatma başarısız ({type(exc).__name__})."


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _front_windows():
    from engines.system.windows import list_windows
    return list_windows()


def _build_action(a: dict) -> Action:
    """Turn declarative expect_title / verify_title / verify_file into checks."""
    expect = str(a.get("expect_title", "")).strip()
    verify = str(a.get("verify_title", "")).strip()
    verify_file = str(a.get("verify_file", "")).strip()
    after = None
    if verify:
        after = checks.title_check(_front_windows, verify, sleep=lambda s: _sleep(s))
    elif verify_file:
        after = checks.file_check(verify_file, sleep=lambda s: _sleep(s))
    return Action(str(a.get("kind", "")), int(a.get("x", 0)), int(a.get("y", 0)), str(a.get("text", "")),
                  tuple(str(k) for k in a.get("keys", []) or []), str(a.get("label", "")),
                  expect=checks.title_check(_front_windows, expect, sleep=lambda s: _sleep(s)) if expect else None,
                  verify=after)


def desktop_act(args: dict) -> str:
    dry = args.get("dry_run", True) is not False
    raw = args.get("actions")
    if not isinstance(raw, list) or not raw:
        return "Hata: actions boş olamaz."
    try:
        items = [a for a in raw if isinstance(a, dict)]
        if not dry and not (items and str(items[0].get("expect_title", "")).strip()):
            return ("Hata: Gerçek çalıştırmada ilk eylemde expect_title (beklenen pencere başlığı) "
                    "zorunlu; ekranın beklenen durumda olduğu doğrulanmadan giriş gönderilmez.")
        actions = [_build_action(a) for a in items]
        monitor = args.get("monitor")
        _CANCEL.clear()
        return _report(_controller(dry).run(str(args.get("app", "")), actions,
                                            monitor=int(monitor) if monitor else None))
    except (TypeError, ValueError):
        return "Hata: actions biçimi geçersiz."
    except Exception as exc:
        return f"Hata: Eylem başarısız ({type(exc).__name__})."


def _in_ws(path: str, must_exist: bool = True) -> str:
    from tools import system_tools
    return str(system_tools.workspace().resolve(path, must_exist=must_exist))


def _guarded(fn):
    def wrapper(args: dict) -> str:
        try:
            return fn(args)
        except (ValueError, OSError, KeyError) as exc:  # FileSafetyError/WorkflowError/FileGuardError
            return f"Hata: {exc}" if isinstance(exc, ValueError) else f"Hata: {type(exc).__name__}"
    return wrapper


@_guarded
def plan_edit_workflow(args: dict) -> str:
    registry = _registry()
    _cached_or_scan(registry)
    plan = plan_workflow(str(args.get("kind", "")), str(args.get("task", "")), _in_ws(str(args.get("src", ""))),
                         registry, prefer=_preferred())
    return plan.render()


@_guarded
def prepare_edit_copy(args: dict) -> str:
    dest = _in_ws(str(args["dest_dir"]), must_exist=False) if args.get("dest_dir") else None
    copy = fileguard.working_copy(_in_ws(str(args.get("src", ""))), dest)
    return f"Çalışma kopyası hazır ve doğrulandı: {copy.path}\nOrijinal değişmedi: {copy.source}"


@_guarded
def verify_export_file(args: dict) -> str:
    minutes = float(args.get("max_age_minutes", 60))
    started = time.time() - max(0.1, minutes) * 60
    return fileguard.verify_export(Path(_in_ws(str(args.get("path", "")))), started_at=started,
                                   min_bytes=int(args.get("min_bytes", 1))).report()


def desktop_stop(args: dict) -> str:
    _CANCEL.set()
    return "Masaüstü eylemleri için iptal isteği gönderildi."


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

    ToolDef("desktop_launch_app",
            "Kayıtlı düzenleme programını (list_editing_apps anahtarı, örn. premiere_pro) başlatır. "
            "Varsayılan dry_run=true: hiçbir şey başlatmaz, onay istemez. Gerçek başlatma için dry_run=false (HUD onayı ister).",
            object_schema({"app": STR, "dry_run": BOOL}, ["app"]), desktop_launch_app, risk="high", timeout_s=30),
    ToolDef("desktop_act",
            "Kayıtlı bir programın ön plandaki penceresine tıklama/yazma/kısayol gönderir. actions: "
            "{kind: click|type|hotkey, x, y, text, keys, label, expect_title, verify_title, verify_file} "
            "listesi. Pencere/monitör her eylemden önce doğrulanır; expect_title eylemden ÖNCE ön plan pencere "
            "başlığında aranır, verify_title/verify_file eylemden SONRA sonucu doğrular; uyuşmazlıkta durur. "
            "Varsayılan dry_run=true (önizleme, onay istemez). Gerçek giriş için dry_run=false (HUD onayı) ve ilk eylemde expect_title şart.",
            object_schema({"app": STR, "monitor": INT, "dry_run": BOOL, "actions": {
                "type": "ARRAY", "items": object_schema({
                    "kind": STR, "x": INT, "y": INT, "text": STR, "label": STR, "expect_title": STR,
                    "verify_title": STR, "verify_file": STR,
                    "keys": {"type": "ARRAY", "items": STR}}, ["kind"])}}, ["app", "actions"]),
            desktop_act, risk="high", timeout_s=300),
    ToolDef("plan_edit_workflow",
            "Video/fotoğraf/içerik üretimi için, KURULU programlara dayalı adım planı çıkarır (hiçbir şey "
            "oluşturmaz/açmaz). kind: video|photo|creator; task: işin tarifi; src: kaynak dosya.",
            object_schema({"kind": STR, "task": STR, "src": STR}, ["kind", "task", "src"]),
            plan_edit_workflow, risk="read", timeout_s=30),
    ToolDef("prepare_edit_copy",
            "Kaynak dosyanın doğrulanmış çalışma kopyasını oluşturur (orijinale dokunmaz, var olan dosyanın "
            "üzerine yazmaz; çalışma alanı içinde).",
            object_schema({"src": STR, "dest_dir": STR}, ["src"]), prepare_edit_copy, risk="write", timeout_s=300),
    ToolDef("verify_export_file",
            "Dışa aktarılan dosyayı doğrular: var mı, yeni mi, boş değil mi, yazımı bitti mi, biçimi uyuyor mu.",
            object_schema({"path": STR, "max_age_minutes": INT, "min_bytes": INT}, ["path"]),
            verify_export_file, risk="read", timeout_s=30),
    ToolDef("desktop_stop", "Çalışan masaüstü eylem dizisini sonraki eylemden önce iptal eder.",
            object_schema(), desktop_stop, risk="read", timeout_s=5),
]
