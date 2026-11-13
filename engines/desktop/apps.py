"""Installed video / photo application discovery and the Application Registry.

Read-only: nothing is launched or modified. Sources, in order of trust:
  1. ``App Paths`` registry entries      (the exe the OS itself resolves)
  2. ``Uninstall`` entries               (install location / icon of a known product)
  3. well-known install folders          (``Program Files\\Adobe\\Adobe Premiere Pro *`` ...)

Only products in ``KNOWN_APPS`` are reported; nothing is guessed from arbitrary executables.
A path is accepted only if it exists, ends in ``.exe`` and lives in a trusted install
location (never Temp, Downloads or the JARVIS project folder).
"""

from __future__ import annotations

import json
import ntpath
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_DIR = str(Path(__file__).resolve().parents[2])


@dataclass(frozen=True)
class AppSpec:
    key: str
    name: str
    category: str  # "video" | "photo"
    exe_names: tuple[str, ...]
    install_globs: tuple[str, ...] = ()
    uninstall_names: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


KNOWN_APPS: tuple[AppSpec, ...] = (
    AppSpec("premiere_pro", "Adobe Premiere Pro", "video", ("Adobe Premiere Pro.exe",),
            (r"Adobe\Adobe Premiere Pro *\Adobe Premiere Pro.exe",), ("premiere pro",),
            ("timeline", "cut", "kesim", "titles", "başlık", "export", "adobe", "montaj")),
    AppSpec("davinci_resolve", "DaVinci Resolve", "video", ("Resolve.exe",),
            (r"Blackmagic Design\DaVinci Resolve\Resolve.exe",), ("davinci resolve",),
            ("color", "grade", "renk", "fusion", "audio", "ses", "montaj", "timeline")),
    AppSpec("after_effects", "Adobe After Effects", "video", ("AfterFX.exe",),
            (r"Adobe\Adobe After Effects *\Support Files\AfterFX.exe",), ("after effects",),
            ("effects", "efekt", "motion", "animasyon", "zoom", "vurgu")),
    AppSpec("kdenlive", "Kdenlive", "video", ("kdenlive.exe",),
            (r"kdenlive\bin\kdenlive.exe",), ("kdenlive",),
            ("timeline", "cut", "kesim", "altyazı", "subtitle", "ücretsiz", "free")),
    AppSpec("shotcut", "Shotcut", "video", ("shotcut.exe",),
            (r"Shotcut\shotcut.exe",), ("shotcut",), ("cut", "kesim", "ücretsiz", "free")),
    AppSpec("photoshop", "Adobe Photoshop", "photo", ("Photoshop.exe",),
            (r"Adobe\Adobe Photoshop *\Photoshop.exe",), ("photoshop",),
            ("layers", "katman", "text", "metin", "thumbnail", "kapak", "retouch", "background",
             "arka", "adobe")),
    AppSpec("gimp", "GIMP", "photo", ("gimp-2.10.exe", "gimp-3.exe", "gimp.exe"),
            (r"GIMP *\bin\gimp-*.exe",), ("gimp",),
            ("layers", "katman", "crop", "kırp", "resize", "ücretsiz", "free", "convert")),
    AppSpec("lightroom", "Adobe Lightroom", "photo", ("Lightroom.exe",),
            (r"Adobe\Adobe Lightroom\lightroom.exe",), ("lightroom",),
            ("color", "renk", "ton", "light", "ışık", "contrast", "kontrast", "adobe")),
    AppSpec("krita", "Krita", "photo", ("krita.exe",),
            (r"Krita (x64)\bin\krita.exe",), ("krita",), ("layers", "katman", "çizim", "paint")),
    AppSpec("paint_net", "Paint.NET", "photo", ("paintdotnet.exe",),
            (r"paint.net\paintdotnet.exe",), ("paint.net",),
            ("crop", "kırp", "resize", "ücretsiz", "free")),
)
CATEGORY_TR = {"video": "video düzenleme", "photo": "fotoğraf düzenleme"}
_BAD_PARTS = {"temp", "tmp", "downloads", "indirilenler", "$recycle.bin"}


def is_trusted_location(path: str, *, project_dir: str = PROJECT_DIR) -> bool:
    """Absolute .exe inside an install folder; never Temp/Downloads or the project folder."""
    text = str(path or "")
    if not ntpath.isabs(text) or not ntpath.splitdrive(text)[0] or not text.lower().endswith(".exe"):
        return False
    norm = ntpath.normcase(ntpath.normpath(text))
    parts = [p for p in norm.split("\\") if p]
    if any(part in _BAD_PARTS for part in parts):
        return False
    if project_dir:
        root = ntpath.normcase(ntpath.normpath(project_dir))
        if norm == root or norm.startswith(root + "\\"):
            return False
    return ("\\program files\\" in norm or "\\program files (x86)\\" in norm
            or "\\appdata\\local\\" in norm)


# ── real discovery sources (Windows) ────────────────────────────────────────
def _program_roots() -> list[Path]:
    roots = []
    for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        value = os.environ.get(env)
        if value and Path(value) not in roots:
            roots.append(Path(value))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots += [Path(local) / "Programs", Path(local)]
    return roots


def real_uninstall_entries() -> list[dict[str, str]]:
    try:
        import winreg
    except ImportError:
        return []
    entries: list[dict[str, str]] = []
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                       (winreg.HKEY_CURRENT_USER, 0)):
        try:
            root = winreg.OpenKey(hive, base, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    with winreg.OpenKey(root, winreg.EnumKey(root, i)) as sub:
                        def value(name: str, sub=sub) -> str:
                            try:
                                return str(winreg.QueryValueEx(sub, name)[0])
                            except OSError:
                                return ""
                        name = value("DisplayName")
                        if name:
                            entries.append({"name": name, "version": value("DisplayVersion"),
                                            "location": value("InstallLocation"),
                                            "icon": value("DisplayIcon")})
                except OSError:
                    continue
    return entries


def real_app_paths() -> dict[str, str]:
    try:
        import winreg
    except ImportError:
        return {}
    found: dict[str, str] = {}
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            root = winreg.OpenKey(hive, base)
        except OSError:
            continue
        with root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    exe = winreg.EnumKey(root, i)
                    with winreg.OpenKey(root, exe) as sub:
                        found[exe.lower()] = str(winreg.QueryValueEx(sub, "")[0]).strip('"')
                except OSError:
                    continue
    return found


def real_glob_install(patterns) -> list[str]:
    hits: list[str] = []
    for root in _program_roots():
        for pattern in patterns:
            try:
                hits += [str(p) for p in root.glob(pattern.replace("\\", "/"))]
            except (OSError, ValueError):
                continue
    return hits


def real_file_version(path: str) -> str | None:
    """Product version from the exe's version resource (None if unavailable)."""
    try:
        import ctypes
        from ctypes import wintypes
        version = ctypes.WinDLL("version", use_last_error=True)
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, buf):
            return None
        ptr, length = ctypes.c_void_p(), wintypes.UINT()
        if not version.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None

        class _Fixed(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in (
                "sig", "struct", "ms", "ls", "pms", "pls", "mask", "flags", "os", "type",
                "subtype", "dms", "dls")]

        info = ctypes.cast(ptr, ctypes.POINTER(_Fixed)).contents
        return f"{info.pms >> 16}.{info.pms & 0xFFFF}.{info.pls >> 16}"
    except Exception:
        return None


def real_find_exe(location: str, names) -> str | None:
    base = Path(location)
    for folder in (base, base / "bin", *([d for d in base.iterdir() if d.is_dir()][:20]
                                          if base.is_dir() else [])):
        for name in names:
            candidate = folder / name
            if candidate.is_file():
                return str(candidate)
    return None


def real_running_names() -> set[str]:
    try:
        import psutil
        return {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
    except Exception:
        return set()


@dataclass
class DiscoverySources:
    uninstall_entries: Callable[[], list[dict[str, str]]] = real_uninstall_entries
    app_paths: Callable[[], dict[str, str]] = real_app_paths
    glob_install: Callable[[Any], list[str]] = real_glob_install
    file_exists: Callable[[str], bool] = lambda p: os.path.isfile(p)
    file_version: Callable[[str], str | None] = real_file_version
    find_exe: Callable[[str, Any], str | None] = real_find_exe
    running_names: Callable[[], set[str]] = real_running_names


@dataclass(frozen=True)
class InstalledApp:
    key: str
    name: str
    category: str
    exe_path: str
    version: str | None
    source: str
    accessible: bool = True
    running: bool = False

    def describe(self) -> str:
        text = f"{self.name} {self.version or 'sürüm bilinmiyor'} ({CATEGORY_TR.get(self.category, self.category)})"
        text += f" — {self.exe_path}"
        if self.running:
            text += " [çalışıyor]"
        if not self.accessible:
            text += " [erişilemiyor]"
        return text


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # one broken source must not hide the others
        return default


class AppRegistry:
    def __init__(self, sources: DiscoverySources | None = None, *,
                 cache_path: Path | str | None = None, project_dir: str = PROJECT_DIR) -> None:
        self.src = sources or DiscoverySources()
        self.cache_path = Path(cache_path) if cache_path else None
        self.project_dir = project_dir
        self._apps: list[InstalledApp] = []

    # ── discovery ───────────────────────────────────────────────────────────
    def _accept(self, path: str | None) -> str | None:
        if path and is_trusted_location(path, project_dir=self.project_dir) \
                and _safe(lambda: self.src.file_exists(path), False):
            return path
        return None

    def _locate(self, spec: AppSpec, entries, app_paths) -> tuple[str, str | None, str] | None:
        for name in spec.exe_names:
            path = self._accept(app_paths.get(name.lower()))
            if path:
                return path, None, "app_paths"
        for entry in entries:
            label = str(entry.get("name", "")).casefold()
            if not any(u in label for u in spec.uninstall_names):
                continue
            location = str(entry.get("location") or "").strip().strip('"')
            path = self._accept(_safe(lambda loc=location: self.src.find_exe(loc, spec.exe_names), None)
                                if location else None)
            if not path:
                icon = re.sub(r",\s*-?\d+$", "", str(entry.get("icon") or "")).strip().strip('"')
                if ntpath.basename(icon).lower() in {n.lower() for n in spec.exe_names}:
                    path = self._accept(icon)
            if path:
                return path, str(entry.get("version") or "") or None, "uninstall"
        if spec.install_globs:
            hits = sorted(_safe(lambda: self.src.glob_install(spec.install_globs), []), reverse=True)
            for hit in hits:
                if ntpath.basename(hit).lower() in {n.lower() for n in spec.exe_names} or "*" in "".join(
                        spec.install_globs):
                    path = self._accept(hit)
                    if path:
                        return path, None, "glob"
        return None

    def scan(self) -> list[InstalledApp]:
        entries = _safe(self.src.uninstall_entries, [])
        app_paths = {k.lower(): v for k, v in _safe(self.src.app_paths, {}).items()}
        running = {n.lower() for n in _safe(self.src.running_names, set())}
        found: list[InstalledApp] = []
        for spec in KNOWN_APPS:
            hit = self._locate(spec, entries, app_paths)
            if hit is None:
                continue
            path, version, source = hit
            version = version or _safe(lambda p=path: self.src.file_version(p), None)
            found.append(InstalledApp(spec.key, spec.name, spec.category, path, version, source,
                                      True, ntpath.basename(path).lower() in running))
        self._apps = found
        self._save()
        return list(found)

    # ── cache (paths only) ──────────────────────────────────────────────────
    def _save(self) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"scanned": time.time(), "apps": [
                {"key": a.key, "name": a.name, "category": a.category, "exe_path": a.exe_path,
                 "version": a.version, "source": a.source} for a in self._apps]}
            self.cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
        except OSError:
            pass  # the cache is an optimisation, never a requirement

    def load(self) -> list[InstalledApp]:
        """Cached apps whose executable still exists and is still trusted."""
        if self.cache_path is None:
            return []
        try:
            rows = json.loads(self.cache_path.read_text(encoding="utf-8")).get("apps", [])
        except (OSError, ValueError, AttributeError):
            return []
        apps = []
        for row in rows if isinstance(rows, list) else []:
            try:
                path = self._accept(str(row["exe_path"]))
                if path:
                    apps.append(InstalledApp(str(row["key"]), str(row["name"]), str(row["category"]),
                                             path, row.get("version"), str(row.get("source", "cache"))))
            except (KeyError, TypeError):
                continue
        self._apps = apps
        return list(apps)

    # ── queries ─────────────────────────────────────────────────────────────
    def apps(self, category: str | None = None) -> list[InstalledApp]:
        return [a for a in self._apps if category in (None, a.category)]

    def get(self, key: str) -> InstalledApp | None:
        return next((a for a in self._apps if a.key == key), None)

    def pick(self, category: str, *, prefer: list[str] | None = None,
             task: str = "") -> InstalledApp | None:
        """Best installed app for the job: user preference, then task fit, then catalog order."""
        candidates = self.apps(category)
        if not candidates:
            return None
        for key in prefer or []:
            hit = next((a for a in candidates if a.key == key), None)
            if hit:
                return hit
        words = set(re.findall(r"\w+", task.casefold()))
        tags = {spec.key: set(spec.tags) for spec in KNOWN_APPS}
        order = {spec.key: i for i, spec in enumerate(KNOWN_APPS)}
        return min(candidates, key=lambda a: (-len(words & tags.get(a.key, set())), order.get(a.key, 99)))

    def explain_missing(self, category: str) -> str:
        names = ", ".join(s.name for s in KNOWN_APPS if s.category == category)
        return (f"Kurulu {CATEGORY_TR.get(category, category)} programı bulunamadı. "
                f"Aranan programlar: {names}. Bunlar zorunlu değil; kurduğunuzda yeniden taranır.")
