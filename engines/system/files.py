"""Workspace-sandboxed file operations.

* Only paths inside a user-registered workspace root are reachable.  Paths are
  resolved (``..``, symlinks, junctions, 8.3 names, UNC) *before* the
  containment check, so no spelling of a path can escape.
* Credential-like files are never readable.
* "Delete" always means Recycle Bin; there is no permanent delete.
* Moves/copies/mkdirs are journaled and undoable.
"""

from __future__ import annotations

import ctypes
import fnmatch
import json
import os
import shutil
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Callable

MAX_LIST = 200
MAX_READ = 20_000
MAX_SEARCH = 100
BULK_THRESHOLD = 5
DENIED_NAMES = {".env", "secrets.json", "api_keys.json", "id_rsa", "id_ed25519", "credentials.json", "token.json"}
DENIED_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx"}
FORBIDDEN_ROOTS = ("windows", "program files", "program files (x86)", "programdata", "appdata")


class FileGuardError(ValueError):
    pass


def _is_forbidden_root(path: Path) -> bool:
    if path.parent == path:  # drive root
        return True
    lowered = [p.lower() for p in path.parts]
    if len(lowered) >= 2 and lowered[1] in FORBIDDEN_ROOTS:
        return True
    return any(part == "appdata" for part in lowered)


class Workspace:
    def __init__(self, get_roots: Callable[[], list[str]], set_roots: Callable[[list[str]], None],
                 journal_path: Path | None = None) -> None:
        self._get, self._set = get_roots, set_roots
        self.journal_path = journal_path
        self._lock = threading.RLock()

    # ── roots ───────────────────────────────────────────────────────────────
    def roots(self) -> list[Path]:
        return [Path(r) for r in self._get() if Path(r).is_dir()]

    def add_root(self, path: str) -> Path:
        resolved = Path(os.path.realpath(os.path.expandvars(os.path.expanduser(str(path)))))
        if not resolved.is_dir():
            raise FileGuardError("Klasör bulunamadı.")
        if _is_forbidden_root(resolved):
            raise FileGuardError("Sürücü kökü veya sistem/AppData klasörü çalışma alanı olamaz.")
        with self._lock:
            current = [str(r) for r in self.roots()]
            if str(resolved) not in current:
                self._set(current + [str(resolved)])
        return resolved

    def remove_root(self, path: str) -> bool:
        target = os.path.realpath(path)
        with self._lock:
            current = [r for r in self._get()]
            kept = [r for r in current if os.path.realpath(r) != target]
            self._set(kept)
            return len(kept) != len(current)

    # ── guard ───────────────────────────────────────────────────────────────
    def resolve(self, path: str, *, must_exist: bool = True) -> Path:
        raw = str(path or "").strip().strip('"')
        if not raw:
            raise FileGuardError("Yol boş.")
        roots = self.roots()
        if not roots:
            raise FileGuardError("Çalışma alanı tanımlı değil; önce bir proje klasörü bağlayın.")
        candidate = Path(os.path.expandvars(os.path.expanduser(raw)))
        if not candidate.is_absolute():
            candidate = roots[0] / candidate
        resolved = Path(os.path.realpath(candidate))
        if not any(self._inside(resolved, root) for root in roots):
            raise FileGuardError("Yol çalışma alanı dışında; erişim engellendi.")
        if must_exist and not resolved.exists():
            raise FileGuardError("Yol bulunamadı.")
        return resolved

    @staticmethod
    def _inside(path: Path, root: Path) -> bool:
        try:
            return os.path.commonpath([os.path.normcase(str(path)), os.path.normcase(str(Path(os.path.realpath(root))))]) \
                == os.path.normcase(str(Path(os.path.realpath(root))))
        except ValueError:  # different drives
            return False

    @staticmethod
    def is_credential_file(path: Path) -> bool:
        return path.name.lower() in DENIED_NAMES or path.suffix.lower() in DENIED_SUFFIXES or path.name.lower().startswith("credentials")

    # ── read-only ops ───────────────────────────────────────────────────────
    def list_dir(self, path: str = ".", limit: int = MAX_LIST) -> list[str]:
        target = self.resolve(path)
        if not target.is_dir():
            raise FileGuardError("Bu bir klasör değil.")
        rows = []
        for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:limit]:
            if self.is_credential_file(child):
                continue
            rows.append(f"{'[K]' if child.is_dir() else '   '} {child.name}" + ("" if child.is_dir() else f"  ({child.stat().st_size:,} B)"))
        return rows

    def read_text(self, path: str, max_bytes: int = MAX_READ) -> str:
        target = self.resolve(path)
        if self.is_credential_file(target):
            raise FileGuardError("Kimlik bilgisi içerebilecek dosya okunamaz.")
        if not target.is_file():
            raise FileGuardError("Bu bir dosya değil.")
        data = target.read_bytes()[: max(1, min(max_bytes, MAX_READ)) + 1]
        if b"\0" in data[:2048]:
            raise FileGuardError("İkili dosya; metin olarak okunamaz.")
        text = data[:max_bytes].decode("utf-8", errors="replace")
        return text + ("\n…(kısaltıldı)" if len(data) > max_bytes else "")

    def search(self, pattern: str, path: str = ".", limit: int = MAX_SEARCH) -> list[str]:
        base = self.resolve(path)
        needle = pattern.strip()
        if not needle:
            raise FileGuardError("Arama ifadesi boş.")
        glob = any(ch in needle for ch in "*?[")
        hits: list[str] = []
        for root, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__", "venv", ".venv"}]
            for name in files + dirs:
                if (fnmatch.fnmatch(name.lower(), needle.lower()) if glob else needle.lower() in name.lower()):
                    full = Path(root) / name
                    if not self.is_credential_file(full):
                        hits.append(str(full))
                        if len(hits) >= limit:
                            return hits
        return hits

    # ── mutating ops (journaled) ────────────────────────────────────────────
    def _journal(self, entry: dict) -> None:
        if not self.journal_path:
            return
        entry["ts"] = time.time()
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, open(self.journal_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def mkdir(self, path: str) -> str:
        target = self.resolve(path, must_exist=False)
        if target.exists():
            raise FileGuardError("Klasör zaten var.")
        target.mkdir(parents=True)
        self._journal({"op": "mkdir", "path": str(target)})
        return f"Klasör oluşturuldu: {target}"

    def copy(self, src: str, dst: str, overwrite: bool = False) -> str:
        source, dest = self.resolve(src), self.resolve(dst, must_exist=False)
        if self.is_credential_file(source):
            raise FileGuardError("Kimlik bilgisi içerebilecek dosya kopyalanamaz.")
        if dest.is_dir():
            dest = dest / source.name
        if dest.exists() and not overwrite:
            raise FileGuardError("Hedef zaten var (overwrite=false).")
        if source.is_dir():
            shutil.copytree(source, dest, dirs_exist_ok=overwrite)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
        self._journal({"op": "copy", "src": str(source), "dst": str(dest)})
        return f"Kopyalandı: {source.name} → {dest}"

    def move(self, src: str, dst: str) -> str:
        source, dest = self.resolve(src), self.resolve(dst, must_exist=False)
        if dest.is_dir():
            dest = dest / source.name
        if dest.exists():
            raise FileGuardError("Hedef zaten var; üzerine yazılmaz.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(dest))
        self._journal({"op": "move", "src": str(source), "dst": str(dest)})
        return f"Taşındı: {source.name} → {dest}"

    def trash(self, path: str) -> str:
        target = self.resolve(path)
        if target in self.roots():
            raise FileGuardError("Çalışma alanı kökü silinemez.")
        send_to_recycle_bin(target)
        self._journal({"op": "trash", "path": str(target)})
        return f"Geri Dönüşüm Kutusu'na taşındı: {target.name} (oradan geri alınabilir)."

    def bulk_preview(self, paths: list[str]) -> str:
        resolved = [self.resolve(p) for p in paths]
        return f"{len(resolved)} öğe etkilenecek:\n" + "\n".join(f"  {p}" for p in resolved[:20])

    def undo_last(self) -> str:
        if not self.journal_path or not self.journal_path.exists():
            return "Geri alınacak işlem yok."
        with self._lock:
            lines = [l for l in self.journal_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            for index in range(len(lines) - 1, -1, -1):
                entry = json.loads(lines[index])
                if entry.get("undone") or entry["op"] == "trash":
                    continue
                message = self._undo(entry)
                entry["undone"] = True
                lines[index] = json.dumps(entry, ensure_ascii=False)
                self.journal_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                return message
        return "Geri alınacak işlem yok (silmeler Geri Dönüşüm Kutusu'ndan geri alınır)."

    def _undo(self, entry: dict) -> str:
        op = entry["op"]
        if op == "move":
            src, dst = Path(entry["src"]), Path(entry["dst"])
            if src.exists():
                raise FileGuardError("Geri alınamadı: özgün konumda başka bir öğe var.")
            shutil.move(str(self.resolve(str(dst))), str(src))
            return f"Geri alındı: {dst.name} eski yerine taşındı."
        if op == "copy":
            send_to_recycle_bin(self.resolve(entry["dst"]))
            return "Geri alındı: kopya Geri Dönüşüm Kutusu'na taşındı."
        if op == "mkdir":
            target = self.resolve(entry["path"])
            if any(target.iterdir()):
                raise FileGuardError("Geri alınamadı: klasör boş değil.")
            target.rmdir()
            return "Geri alındı: boş klasör kaldırıldı."
        raise FileGuardError("Bu işlem geri alınamaz.")


# ── Recycle Bin (SHFileOperationW) ──────────────────────────────────────────
class _SHFILEOPSTRUCT(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def send_to_recycle_bin(path: Path) -> None:
    if os.name != "nt":
        raise FileGuardError("Geri Dönüşüm Kutusu yalnızca Windows'ta desteklenir.")
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = _SHFILEOPSTRUCT()
    op.wFunc = FO_DELETE
    op.pFrom = str(path) + "\0"  # double-null terminated by ctypes' own terminator
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0 or op.fAnyOperationsAborted:
        raise FileGuardError(f"Geri Dönüşüm Kutusu'na taşınamadı (kod {result}).")
