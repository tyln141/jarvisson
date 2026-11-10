"""Unified-diff applier with all-or-nothing semantics, backups and undo.

* Every target path goes through the workspace guard (no escape, no credential files).
* ``.git`` internals are never patchable.
* JARVIS's own source tree is refused unless ``JARVIS_FEATURE_DEV_SELF_MODIFY=1``
  (self-modification is off by default).
* Context lines must match exactly; nothing is written unless every hunk of every file applies.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from engines.system.files import FileGuardError, Workspace

JARVIS_ROOT = Path(__file__).resolve().parents[2]
MAX_PATCH_BYTES = 200_000
MAX_FILE_BYTES = 2_000_000
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PatchError(ValueError):
    pass


@dataclass
class FilePatch:
    path: str
    is_new: bool
    hunks: list[tuple[int, list[str]]] = field(default_factory=list)  # (old_start, raw hunk lines)


def _strip_prefix(name: str) -> str:
    name = name.split("\t")[0].strip().strip('"')
    return name[2:] if name[:2] in ("a/", "b/") else name


def parse_patch(text: str) -> list[FilePatch]:
    if len(text.encode("utf-8")) > MAX_PATCH_BYTES:
        raise PatchError("Yama çok büyük.")
    lines = text.replace("\r\n", "\n").split("\n")
    patches: list[FilePatch] = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("--- "):
            old, new = _strip_prefix(lines[i][4:]), None
            if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
                raise PatchError("Geçersiz yama: '+++' satırı eksik.")
            new = _strip_prefix(lines[i + 1][4:])
            if new == "/dev/null":
                raise PatchError("Dosya silme yamaları desteklenmiyor (file_trash kullanın).")
            patch = FilePatch(new, old == "/dev/null")
            i += 2
            while i < len(lines) and not lines[i].startswith("--- "):
                match = _HUNK.match(lines[i])
                if match:
                    start, body = int(match.group(1)), []
                    old_len = int(match.group(2) or 1)
                    new_len = int(match.group(4) or 1)
                    i += 1
                    seen_old = seen_new = 0
                    while i < len(lines) and (seen_old < old_len or seen_new < new_len):
                        line = lines[i]
                        if line.startswith("\\"):
                            i += 1
                            continue
                        tag = line[:1] or " "
                        if tag not in " +-":
                            raise PatchError("Geçersiz yama satırı.")
                        body.append(tag + line[1:])
                        seen_old += tag in " -"
                        seen_new += tag in " +"
                        i += 1
                    missing = old_len - seen_old
                    if i >= len(lines) and missing > 0 and missing == new_len - seen_new:
                        # stripped trailing blank context lines at end of input (common in model output)
                        body.extend([" "] * missing)
                        seen_old, seen_new = old_len, new_len
                    if seen_old != old_len or seen_new != new_len:
                        raise PatchError("Hunk uzunluğu başlıkla uyuşmuyor.")
                    patch.hunks.append((start, body))
                else:
                    i += 1
            if not patch.hunks:
                raise PatchError(f"{patch.path}: hunk yok.")
            patches.append(patch)
        else:
            i += 1
    if not patches:
        raise PatchError("Yamada dosya bulunamadı.")
    return patches


def _apply_hunks(original: list[str], hunks: list[tuple[int, list[str]]], name: str) -> list[str]:
    result = list(original)
    delta = 0
    for start, body in hunks:
        old_block = [l[1:] for l in body if l[0] in " -"]
        new_block = [l[1:] for l in body if l[0] in " +"]
        expected = max(0, start - 1 + delta)
        candidates = [p for p in range(len(result) - len(old_block) + 1) if result[p:p + len(old_block)] == old_block]
        if not old_block:
            candidates = [min(expected, len(result))]
        if not candidates:
            raise PatchError(f"{name}: hunk bağlamı dosyayla eşleşmiyor (dosya değişmiş olabilir).")
        pos = min(candidates, key=lambda p: abs(p - expected))
        result[pos:pos + len(old_block)] = new_block
        delta += len(new_block) - len(old_block)
    return result


class PatchApplier:
    def __init__(self, workspace: Workspace, backup_dir: Path) -> None:
        self.ws, self.backup_dir = workspace, Path(backup_dir)

    def _guard(self, rel: str, must_exist: bool) -> Path:
        target = self.ws.resolve(rel, must_exist=must_exist)
        if ".git" in {p.lower() for p in target.parts}:
            raise PatchError("'.git' dizini yamalanamaz.")
        if self.ws.is_credential_file(target):
            raise PatchError("Kimlik bilgisi dosyaları yamalanamaz.")
        from core.features import is_enabled
        try:
            target.relative_to(JARVIS_ROOT.resolve())
            inside_self = True
        except ValueError:
            inside_self = False
        if inside_self and not is_enabled("dev_self_modify"):
            raise PatchError("JARVIS kendi kaynak kodunu varsayılan olarak değiştiremez.")
        return target

    def apply(self, patch_text: str, *, dry_run: bool = False) -> list[str]:
        patches = parse_patch(patch_text)
        planned: list[tuple[Path, str, bool, bytes | None]] = []
        for fp in patches:
            try:
                target = self._guard(fp.path, must_exist=not fp.is_new)
            except FileGuardError as exc:
                raise PatchError(str(exc)) from exc
            if fp.is_new and target.exists():
                raise PatchError(f"{fp.path}: yeni dosya zaten var.")
            raw = b"" if fp.is_new else target.read_bytes()
            if len(raw) > MAX_FILE_BYTES:
                raise PatchError(f"{fp.path}: dosya çok büyük.")
            if b"\0" in raw[:2048]:
                raise PatchError(f"{fp.path}: ikili dosya yamalanamaz.")
            text = raw.decode("utf-8")
            crlf = "\r\n" in text
            lines = text.replace("\r\n", "\n").split("\n")
            trailing = lines and lines[-1] == ""
            if trailing:
                lines.pop()
            patched = _apply_hunks(lines, fp.hunks, fp.path)
            out = "\n".join(patched) + ("\n" if (trailing or fp.is_new) and patched else "")
            if crlf:
                out = out.replace("\n", "\r\n")
            planned.append((target, out, fp.is_new, None if fp.is_new else raw))
        summary = [f"{'yeni' if new else 'değişti'}: {t}" for t, _o, new, _r in planned]
        if dry_run:
            return summary
        stamp = f"{int(time.time() * 1000)}"
        folder = self.backup_dir / stamp
        folder.mkdir(parents=True, exist_ok=True)
        manifest = []
        for index, (target, out, new, original) in enumerate(planned):
            if original is not None:
                (folder / f"{index}.bak").write_bytes(original)
            manifest.append({"path": str(target), "new": new, "bak": None if new else f"{index}.bak"})
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        written: list[Path] = []
        try:
            for target, out, new, _original in planned:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(out, encoding="utf-8", newline="")
                written.append(target)
        except OSError as exc:  # roll back partial writes
            self._restore(folder)
            raise PatchError(f"Yazma hatası, geri alındı: {exc}") from exc
        return summary + [f"geri alma kaydı: {stamp}"]

    def _restore(self, folder: Path) -> int:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest:
            target = Path(entry["path"])
            if entry["new"]:
                target.unlink(missing_ok=True)
            else:
                shutil.copyfile(folder / entry["bak"], target)
        return len(manifest)

    def undo_last(self) -> str:
        if not self.backup_dir.is_dir():
            return "Geri alınacak yama yok."
        for folder in sorted((p for p in self.backup_dir.iterdir() if p.is_dir()), reverse=True):
            if (folder / "manifest.json").exists() and not (folder / "undone").exists():
                count = self._restore(folder)
                (folder / "undone").write_text("1")
                return f"Son yama geri alındı ({count} dosya)."
        return "Geri alınacak yama yok."
