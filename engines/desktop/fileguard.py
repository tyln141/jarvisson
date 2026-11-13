"""File safety for editing workflows (Phase 5.6).

* originals are never edited: work happens on a verified copy
* nothing is overwritten silently; the source can never be an output
* before/after snapshots show whether the original changed
* an export counts only after it is verified (exists, fresh, non-empty, stable, right format)
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

HASH_LIMIT = 64 * 1024 * 1024  # larger files are compared by size + mtime only
MTIME_TOLERANCE = 2.0


class FileSafetyError(ValueError):
    pass


@dataclass(frozen=True)
class FileState:
    exists: bool
    size: int = 0
    mtime_ns: int = 0
    sha256: str | None = None


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def snapshot(path: Path | str) -> FileState:
    p = Path(path)
    try:
        stat = p.stat()
    except OSError:
        return FileState(False)
    if not p.is_file():
        return FileState(False)
    return FileState(True, stat.st_size, stat.st_mtime_ns, _hash(p) if stat.st_size <= HASH_LIMIT else None)


def unchanged(path: Path | str, before: FileState) -> bool:
    now = snapshot(path)
    if now.exists != before.exists:
        return False
    if not now.exists:
        return True
    if now.size != before.size:
        return False
    if before.sha256 is not None:
        return now.sha256 == before.sha256
    return now.mtime_ns == before.mtime_ns


def unique_path(path: Path | str) -> Path:
    p = Path(path)
    if not p.exists():
        return p
    n = 2
    while True:
        candidate = p.with_name(f"{p.stem}_{n}{p.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


@dataclass(frozen=True)
class WorkingCopy:
    path: Path
    source: Path
    source_state: FileState


def _is_secret(path: Path) -> bool:
    from engines.system.files import Workspace
    return Workspace.is_credential_file(path)


def working_copy(src: Path | str, dest_dir: Path | str | None = None, tag: str = "edit") -> WorkingCopy:
    source = Path(src)
    if not source.is_file():
        raise FileSafetyError("Kaynak dosya bulunamadı veya klasör.")
    if _is_secret(source):
        raise FileSafetyError("Gizli/kimlik bilgisi dosyaları kopyalanmaz.")
    folder = Path(dest_dir) if dest_dir else source.parent
    folder.mkdir(parents=True, exist_ok=True)
    before = snapshot(source)
    target = unique_path(folder / f"{source.stem}_{tag}{source.suffix}")
    try:
        shutil.copy2(source, target)
    except OSError as exc:
        raise FileSafetyError(f"Kopyalanamadı ({type(exc).__name__}).") from exc
    copied = snapshot(target)
    ok = copied.exists and copied.size == before.size and (
        before.sha256 is None or copied.sha256 == before.sha256)
    if not ok:
        target.unlink(missing_ok=True)
        raise FileSafetyError("Kopya doğrulanamadı; silindi. Orijinal değişmedi.")
    if not unchanged(source, before):
        raise FileSafetyError("Kopyalama sırasında orijinal değişti.")
    return WorkingCopy(target, source, before)


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def check_output_target(out: Path | str, *, source: Path | str | None = None,
                        overwrite: bool = False) -> Path:
    target = Path(out)
    if source is not None and _same(target, Path(source)):
        raise FileSafetyError("Çıktı orijinal dosyanın üzerine yazılamaz.")
    if not target.parent.is_dir():
        raise FileSafetyError("Çıktı klasörü yok.")
    if target.exists() and not overwrite:
        raise FileSafetyError(
            f"Çıktı zaten var; üzerine yazılmadı. Boş bir ad: {unique_path(target).name}")
    return target


# ── export verification ─────────────────────────────────────────────────────
def _mp4(head: bytes) -> bool:
    return head[4:8] in (b"ftyp", b"moov", b"wide", b"free", b"mdat")


MAGIC: dict[str, Callable[[bytes], bool]] = {
    ".mp4": _mp4, ".mov": _mp4, ".m4v": _mp4, ".m4a": _mp4,
    ".mkv": lambda h: h.startswith(b"\x1a\x45\xdf\xa3"), ".webm": lambda h: h.startswith(b"\x1a\x45\xdf\xa3"),
    ".avi": lambda h: h[:4] == b"RIFF" and h[8:11] == b"AVI",
    ".wav": lambda h: h[:4] == b"RIFF" and h[8:12] == b"WAVE",
    ".mp3": lambda h: h.startswith(b"ID3") or h[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
    ".png": lambda h: h.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda h: h.startswith(b"\xff\xd8\xff"), ".jpeg": lambda h: h.startswith(b"\xff\xd8\xff"),
    ".gif": lambda h: h[:6] in (b"GIF87a", b"GIF89a"),
    ".webp": lambda h: h[:4] == b"RIFF" and h[8:12] == b"WEBP",
    ".bmp": lambda h: h.startswith(b"BM"),
    ".tif": lambda h: h[:4] in (b"II*\x00", b"MM\x00*"), ".tiff": lambda h: h[:4] in (b"II*\x00", b"MM\x00*"),
    ".psd": lambda h: h.startswith(b"8BPS"),
}


@dataclass
class VerifyResult:
    ok: bool
    path: Path
    size: int = 0
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def report(self) -> str:
        if self.ok:
            text = f"Çıktı doğrulandı: {self.path.name} ({self.size} bayt)"
            return text + (" — uyarı: " + "; ".join(self.warnings) if self.warnings else "")
        return f"Çıktı doğrulanamadı: {self.path.name} — " + "; ".join(self.problems)


def verify_export(path: Path | str, *, started_at: float, min_bytes: int = 1, settle: float = 0.5,
                  sleep: Callable[[float], None] = time.sleep,
                  size_of: Callable[[Path], int] | None = None) -> VerifyResult:
    p = Path(path)
    result = VerifyResult(False, p)
    try:
        stat = p.stat()
    except OSError:
        result.problems.append("dosya yok")
        return result
    if not p.is_file():
        result.problems.append("çıktı bir dosya değil")
        return result
    result.size = stat.st_size
    if stat.st_size < max(1, min_bytes):
        result.problems.append(f"dosya çok küçük ({stat.st_size} bayt)")
    if stat.st_mtime < started_at - MTIME_TOLERANCE:
        result.problems.append("dosya işlemden önceki eski bir dosya (yeni çıktı üretilmemiş)")
    measure = size_of or (lambda q: q.stat().st_size)
    try:
        first = measure(p)
        sleep(settle)
        second = measure(p)
    except OSError:
        result.problems.append("dosya okunamadı")
    else:
        if first != second:
            result.problems.append("dosya hâlâ yazılıyor (boyut değişiyor)")
    check = MAGIC.get(p.suffix.lower())
    if check is None:
        result.warnings.append(f"{p.suffix or 'uzantısız'} biçimi içerik olarak doğrulanamadı")
    elif stat.st_size:
        try:
            with open(p, "rb") as handle:
                head = handle.read(32)
        except OSError:
            head = b""
            result.problems.append("dosya okunamadı")
        if head and not check(head):
            result.problems.append(f"içerik {p.suffix} biçimiyle uyuşmuyor")
    result.ok = not result.problems
    return result
