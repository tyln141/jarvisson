"""
Uygulama açma — Windows için os.startfile / start komutu ile çalışır.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path


APP_ALIASES = {
    "edge":              "msedge",
    "microsoft edge":    "msedge",
    "chrome":            "chrome",
    "google chrome":     "chrome",
    "firefox":           "firefox",
    "terminal":          "cmd",
    "cmd":               "cmd",
    "powershell":        "powershell",
    "explorer":          "explorer",
    "dosya gezgini":     "explorer",
    "file explorer":     "explorer",
    "spotify":           "Spotify",
    "vscode":            "code",
    "vs code":           "code",
    "code":              "code",
    "discord":           "Discord",
    "slack":             "Slack",
    "whatsapp":          "WhatsApp",
    "telegram":          "Telegram",
    "zoom":              "Zoom",
    "notepad":           "notepad",
    "notlar":            "notepad",
    "not defteri":       "notepad",
    "word":              "winword",
    "excel":             "excel",
    "powerpoint":        "powerpnt",
    "calculator":        "calc",
    "hesap makinesi":    "calc",
    "task manager":      "taskmgr",
    "görev yöneticisi":  "taskmgr",
    "settings":          "ms-settings:",
    "ayarlar":           "ms-settings:",
    "paint":             "mspaint",
    "wordpad":           "wordpad",
    "snipping tool":     "SnippingTool",
    "ekran alıntısı":    "SnippingTool",
    "photos":            "ms-photos:",
    "fotoğraflar":       "ms-photos:",
    "maps":              "bingmaps:",
    "haritalar":         "bingmaps:",
    "mail":              "outlookmail:",
    "calendar":          "outlookcal:",
    "takvim":            "outlookcal:",
    "store":             "ms-windows-store:",
    "mağaza":            "ms-windows-store:",
    "music":             "mswindowsmusic:",
    "müzik":             "mswindowsmusic:",
    "notion":            "Notion",
}

URI_SCHEMES = {
    "ms-settings:", "ms-photos:", "bingmaps:", "outlookmail:",
    "outlookcal:", "ms-windows-store:", "mswindowsmusic:",
}


PROJECT_DIR = Path(__file__).resolve().parent.parent
_PLAIN_NAME_RE = re.compile(r"^[\w][\w .+&()'-]{0,63}$", re.UNICODE)


def _start_menu_dirs() -> list[Path]:
    dirs = []
    for env_name in ("ProgramData", "APPDATA"):
        base = os.environ.get(env_name)
        if base:
            dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
    return dirs


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _find_start_menu_shortcut(name: str) -> Path | None:
    """Look up an *installed* app by Start Menu shortcut name (exact, then prefix)."""
    needle = _normalize(name)
    exact = prefix = None
    for directory in _start_menu_dirs():
        try:
            shortcuts = list(directory.rglob("*.lnk"))
        except OSError:
            continue
        for shortcut in shortcuts:
            stem = _normalize(shortcut.stem)
            if "uninstall" in stem or "kaldır" in stem:
                continue
            if stem == needle:
                exact = exact or shortcut
            elif len(needle) >= 3 and stem.startswith(needle):
                prefix = prefix or shortcut
    return exact or prefix


def _is_outside_project(path: str) -> bool:
    """Reject executables resolved from the working/project directory."""
    try:
        resolved = Path(path).resolve()
        for forbidden in (Path.cwd().resolve(), PROJECT_DIR):
            if resolved == forbidden or forbidden in resolved.parents:
                return False
    except OSError:
        return False
    return True


def _open_unlisted(app_name: str) -> str:
    """Names that are not in the alias table: plain installed-app names only."""
    if not _PLAIN_NAME_RE.match(app_name):
        return (
            "Güvenlik: Yalnızca uygulama adı kabul edilir; dosya yolu, URL veya "
            "özel protokol açılamaz."
        )

    exe_path = shutil.which(app_name)
    if exe_path and _is_outside_project(exe_path):
        try:
            subprocess.Popen([exe_path], shell=False)
            return f"{app_name} açıldı."
        except Exception as e:
            return f"'{app_name}' açılamadı: {e}"

    shortcut = _find_start_menu_shortcut(app_name)
    if shortcut is not None:
        try:
            os.startfile(str(shortcut))
            return f"{app_name} açıldı."
        except Exception as e:
            return f"'{app_name}' açılamadı: {e}"

    return f"'{app_name}' yüklü uygulamalar arasında bulunamadı."


def open_app(app_name: str) -> str:
    if not app_name or not str(app_name).strip():
        return "Uygulama adı belirtilmedi."

    app_name = str(app_name).strip()
    normalized = app_name.lower()
    resolved = APP_ALIASES.get(normalized)
    if resolved is None:
        return _open_unlisted(app_name)

    # Aşağısı: koddaki güvenilir alias tablosu (önceki davranış korunur).
    # URI scheme (ms-settings: vb.)
    if any(resolved.startswith(scheme) for scheme in URI_SCHEMES):
        try:
            os.startfile(resolved)
            return f"{app_name} açıldı."
        except Exception as e:
            return f"'{app_name}' açılamadı: {e}"

    # PATH'teki executable
    exe_path = shutil.which(resolved)
    if exe_path:
        try:
            subprocess.Popen([exe_path], shell=False)
            return f"{app_name} açıldı."
        except Exception as e:
            return f"'{app_name}' açılamadı: {e}"

    # Alias tablosundaki ad için Windows ilişkilendirmesi (örn. App Paths).
    try:
        os.startfile(resolved)
        return f"{app_name} açıldı."
    except Exception as e:
        return f"'{app_name}' bulunamadı veya açılamadı: {e}"
