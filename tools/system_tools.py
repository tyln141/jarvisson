"""System Engine tools: monitors, windows, telemetry, sandboxed workspace files."""

from __future__ import annotations

from functools import lru_cache

from core.dynamic_tools import ToolDef, object_schema
from engines.system import files as files_mod, monitors, telemetry, windows

STR = {"type": "STRING"}
INT = {"type": "INTEGER"}
BOOL = {"type": "BOOLEAN"}


@lru_cache(maxsize=1)
def _default_workspace() -> files_mod.Workspace:
    from app_config import load_app_config, save_app_config
    from core.jobs import default_data_dir

    def get() -> list[str]:
        value = load_app_config().get("workspaces", [])
        return [str(v) for v in value] if isinstance(value, list) else []

    def put(roots: list[str]) -> None:
        save_app_config({"workspaces": roots})

    return files_mod.Workspace(get, put, default_data_dir() / "file_journal.jsonl")


def workspace() -> files_mod.Workspace:
    return _default_workspace()


def _guard(fn):
    def wrapper(args: dict) -> str:
        try:
            return fn(args)
        except files_mod.FileGuardError as exc:
            return f"Hata: {exc}"
        except OSError as exc:
            return f"Hata: {exc.strerror or exc}"
    return wrapper


# ── monitors / windows ──────────────────────────────────────────────────────
def list_monitors_tool(args: dict) -> str:
    mons = monitors.list_monitors()
    return "\n".join(m.describe() for m in mons) if mons else "Monitör bilgisi alınamadı."


def list_windows_tool(args: dict) -> str:
    rows = windows.list_windows()
    return "\n".join(w.describe() for w in rows) if rows else "Açık pencere bulunamadı."


def _one_window(args: dict):
    query = str(args.get("window", "")).strip()
    matches = windows.find_windows(query)
    if not matches:
        return None, f"Hata: '{query}' ile eşleşen pencere yok."
    if len(matches) > 1:
        return None, "Birden fazla pencere eşleşti, hangisi?\n" + "\n".join(w.describe() for w in matches[:8])
    return matches[0], ""


def focus_window_tool(args: dict) -> str:
    win, err = _one_window(args)
    if not win:
        return err
    return f"'{win.title[:50]}' öne alındı." if windows.focus_window(win.hwnd) else \
        "Pencere öne alınamadı (Windows odak değişimini engelledi olabilir)."


def move_window_tool(args: dict) -> str:
    win, err = _one_window(args)
    if not win:
        return err
    return windows.move_window_to_monitor(win.hwnd, int(args.get("monitor", 0)), bool(args.get("maximize", False)))


def close_window_tool(args: dict) -> str:
    win, err = _one_window(args)
    if not win:
        return err
    return f"'{win.title[:50]}' için kapatma isteği gönderildi." if windows.close_window(win.hwnd) else "Hata: Pencere kapatılamadı."


def system_status(args: dict) -> str:
    return telemetry.format_status(telemetry.snapshot())


# ── workspace / files ───────────────────────────────────────────────────────
def workspace_list(args: dict) -> str:
    roots = workspace().roots()
    return "Çalışma alanları:\n" + "\n".join(f"  {r}" for r in roots) if roots else \
        "Çalışma alanı tanımlı değil. HUD'da 'Proje bağla' ile klasör ekleyin."


@_guard
def workspace_add(args: dict) -> str:
    return f"Çalışma alanı eklendi: {workspace().add_root(str(args.get('path', '')))}"


@_guard
def file_list(args: dict) -> str:
    return "\n".join(workspace().list_dir(str(args.get("path", ".")))) or "(boş klasör)"


@_guard
def file_read(args: dict) -> str:
    return workspace().read_text(str(args.get("path", "")), int(args.get("max_bytes", files_mod.MAX_READ)))


@_guard
def file_search(args: dict) -> str:
    hits = workspace().search(str(args.get("pattern", "")), str(args.get("path", ".")))
    return "\n".join(hits) if hits else "Eşleşme yok."


@_guard
def file_mkdir(args: dict) -> str:
    return workspace().mkdir(str(args.get("path", "")))


@_guard
def file_copy(args: dict) -> str:
    return workspace().copy(str(args.get("src", "")), str(args.get("dst", "")), bool(args.get("overwrite", False)))


@_guard
def file_move(args: dict) -> str:
    return workspace().move(str(args.get("src", "")), str(args.get("dst", "")))


@_guard
def file_trash(args: dict) -> str:
    return workspace().trash(str(args.get("path", "")))


@_guard
def file_undo(args: dict) -> str:
    return workspace().undo_last()


TOOLS = [
    ToolDef("list_monitors", "Bağlı monitörleri (indeks, çözünürlük, konum, ölçek) listeler.", object_schema(), list_monitors_tool, risk="read"),
    ToolDef("list_windows", "Açık pencereleri hangi monitörde olduklarıyla listeler.", object_schema(), list_windows_tool, risk="read"),
    ToolDef("focus_window", "Bir pencereyi öne getirir. window: başlık/süreç parçası veya numara.",
            object_schema({"window": STR}, ["window"]), focus_window_tool, risk="write"),
    ToolDef("move_window", "Bir pencereyi belirtilen monitöre taşır (isteğe bağlı tam ekran).",
            object_schema({"window": STR, "monitor": INT, "maximize": BOOL}, ["window", "monitor"]), move_window_tool, risk="write"),
    ToolDef("close_window", "Bir pencereye nazikçe kapatma isteği gönderir (kaydetmeyi sorabilir).",
            object_schema({"window": STR}, ["window"]), close_window_tool, risk="high"),
    ToolDef("system_status", "CPU, RAM, GPU, disk, ağ, pil ve en yoğun süreçleri gerçek zamanlı söyler.",
            object_schema(), system_status, risk="read", timeout_s=30),
    ToolDef("workspace_list", "Bağlı çalışma alanı klasörlerini listeler.", object_schema(), workspace_list, risk="read"),
    ToolDef("workspace_add", "Bir klasörü çalışma alanı olarak bağlar (dosya araçları yalnızca bunların içinde çalışır).",
            object_schema({"path": STR}, ["path"]), workspace_add, risk="write"),
    ToolDef("file_list", "Çalışma alanındaki bir klasörün içeriğini listeler.",
            object_schema({"path": STR}), file_list, risk="read"),
    ToolDef("file_read", "Çalışma alanındaki bir metin dosyasını okur (kimlik bilgisi dosyaları hariç).",
            object_schema({"path": STR, "max_bytes": INT}, ["path"]), file_read, risk="read", taints=True),
    ToolDef("file_search", "Çalışma alanında dosya/klasör adına göre arar (joker * ? destekli).",
            object_schema({"pattern": STR, "path": STR}, ["pattern"]), file_search, risk="read"),
    ToolDef("file_mkdir", "Çalışma alanında klasör oluşturur.", object_schema({"path": STR}, ["path"]), file_mkdir, risk="write"),
    ToolDef("file_copy", "Çalışma alanı içinde dosya/klasör kopyalar (varsayılan üzerine yazmaz).",
            object_schema({"src": STR, "dst": STR, "overwrite": BOOL}, ["src", "dst"]), file_copy, risk="write"),
    ToolDef("file_move", "Çalışma alanı içinde dosya/klasör taşır/yeniden adlandırır (üzerine yazmaz).",
            object_schema({"src": STR, "dst": STR}, ["src", "dst"]), file_move, risk="write"),
    ToolDef("file_trash", "Dosya/klasörü Geri Dönüşüm Kutusu'na gönderir (kalıcı silme yoktur).",
            object_schema({"path": STR}, ["path"]), file_trash, risk="high"),
    ToolDef("file_undo", "Son taşıma/kopyalama/klasör oluşturma işlemini geri alır.", object_schema(), file_undo, risk="write"),
]
