"""Skill discovery, security analysis and quarantined installation (Phase 6).

Skills stay text-only. This module never approves anything: an installed skill lands in
``skills/`` as ``quarantined`` (or ``changed`` when it replaces an approved one) and stays
invisible to the model until the user approves it on the HUD, which pins its hash.
There is no network code here; a downloaded skill folder is installed only from a local path.
"""

from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from .skills import SkillRegistry, hash_dir

MAX_SKILL_BYTES = 200_000
_DANGEROUS = (
    (re.compile(r"(?i)\brm\s+-[a-z]*r[a-z]*f|\bremove-item\b[^\n]*-recurse|\bdel\s+/[sq]|\bformat\s+[a-z]:"),
     "yıkıcı silme/biçimlendirme komutu (rm -rf / Remove-Item -Recurse / del /s / format)"),
    (re.compile(r"(?i)powershell[^\n]*\s-e(nc|ncodedcommand)\b|\binvoke-expression\b|\biex\s"),
     "gizlenmiş/dinamik PowerShell çalıştırma (powershell -enc / Invoke-Expression)"),
    (re.compile(r"(?i)\b(curl|wget)\b[^\n|]*\|\s*(sh|bash|zsh|iex|powershell)"),
     "indirilen betiği doğrudan çalıştırma (curl | sh)"),
)
_URL = re.compile(r"https?://[^\s)>\"']+", re.I)


class SkillInstallError(ValueError):
    pass


@dataclass
class SkillReport:
    name: str
    path: Path
    ok: bool
    version: str = ""
    description: str = ""
    tools: list[tuple[str, str]] = field(default_factory=list)
    files: list[tuple[str, int]] = field(default_factory=list)
    total_bytes: int = 0
    digest: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    installed: bool = False

    def render(self) -> str:
        lines = [f"Skill: {self.name} {self.version} — {self.description}",
                 f"Boyut: {self.total_bytes} bayt, {len(self.files)} dosya",
                 "Önerdiği araçlar: " + (", ".join(f"{t} ({r})" for t, r in self.tools) or "yok")]
        if self.installed:
            lines.append("Zaten kurulu (güncelleme için replace gerekir).")
        if self.errors:
            lines.append("KURULAMAZ: " + "; ".join(self.errors))
        if self.flags or self.warnings:
            lines.append("DİKKAT: " + "; ".join(self.flags + self.warnings))
        if self.ok and not (self.flags or self.warnings):
            lines.append("Statik denetim: sorun bulunmadı (yine de kurulum karantinada başlar).")
        return "\n".join(lines)


def analyze(folder: Path | str, registry: SkillRegistry) -> SkillReport:
    path = Path(folder)
    info = registry.audit(path)
    report = SkillReport(info.name, path, False, info.version, info.description,
                         [(t, registry.tool_risks.get(t, "?")) for t in info.tools],
                         digest=info.digest, errors=list(info.errors), warnings=list(info.warnings))
    texts = []
    try:
        for file in sorted(p for p in path.rglob("*") if p.is_file()):
            size = file.stat().st_size
            report.files.append((file.relative_to(path).as_posix(), size))
            report.total_bytes += size
            if file.suffix.lower() in (".md", ".txt"):
                texts.append(file.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        report.errors.append("Dosyalar okunamadı.")
    if report.total_bytes > MAX_SKILL_BYTES:
        report.errors.append(f"Skill çok büyük ({report.total_bytes} > {MAX_SKILL_BYTES} bayt).")
    blob = "\n".join(texts)
    for pattern, label in _DANGEROUS:
        if pattern.search(blob):
            report.flags.append(label)
    urls = {m.group(0) for m in _URL.finditer(blob)}
    if urls:
        report.flags.append(f"dış bağlantı: {len(urls)} adet ({', '.join(sorted(urls)[:3])})")
    report.ok = not report.errors
    if not report.ok:
        report.digest = ""
    report.installed = (registry.skills_dir / report.name).exists()
    return report


def discover(sources: list[Path | str], registry: SkillRegistry) -> list[SkillReport]:
    found: list[SkillReport] = []
    for source in sources:
        base = Path(source)
        if not base.is_dir():
            continue
        for folder in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")):
            if (folder / "manifest.json").is_file():
                found.append(analyze(folder, registry))
    return found


@dataclass
class InstallResult:
    name: str
    installed: bool
    state: str
    message: str
    backup: Path | None = None


def install(src: Path | str, registry: SkillRegistry, *, replace: bool = False,
            now=time.time) -> InstallResult:
    source = Path(src).resolve()
    skills_dir = registry.skills_dir.resolve()
    if source == skills_dir or skills_dir in source.parents:
        raise SkillInstallError("Kaynak zaten skills/ klasörünün içinde.")
    report = analyze(source, registry)
    if not report.ok:
        raise SkillInstallError("Skill kurulamaz: " + "; ".join(report.errors))
    if report.name in registry._load_trust().get("blocked", []):
        raise SkillInstallError("Bu skill kullanıcı tarafından engellenmiş; önce engeli kaldırın.")
    dest = skills_dir / report.name
    if dest.exists() and not replace:
        raise SkillInstallError("Aynı adlı skill zaten kurulu; üzerine yazılmadı (replace gerekir).")
    skills_dir.mkdir(parents=True, exist_ok=True)
    staging = skills_dir / f".incoming-{report.name}"
    shutil.rmtree(staging, ignore_errors=True)
    backup: Path | None = None
    try:
        shutil.copytree(source, staging)
        if hash_dir(staging) != report.digest:
            raise SkillInstallError("Kopya doğrulanamadı (hash uyuşmuyor); kurulum iptal edildi.")
        if dest.exists():
            backup = skills_dir / ".backup" / f"{report.name}-{int(now() * 1000)}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dest), str(backup))
        staging.rename(dest)
    except OSError as exc:
        raise SkillInstallError(f"Kurulum başarısız ({type(exc).__name__}).") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    state = next((s.state for s in registry.scan() if s.name == report.name), "quarantined")
    note = " Dikkat işaretleri var, raporu okuyun." if report.flags else ""
    return InstallResult(report.name, True, state,
                         f"'{report.name}' karantinada ({state}). Model göremez; HUD'dan inceleyip onaylayın.{note}",
                         backup)
