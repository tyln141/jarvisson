"""Test-driven developer mission (Phase 6).

scope -> draft (validated by a dry run, nothing written) -> APPROVED diff (the caller binds the
approval to the patch hash) -> baseline tests -> guarded apply -> tests -> report.
A failing result rolls the patch back and verifies the files are byte-identical again.
The patch itself always goes through ``PatchApplier`` (workspace guard, no .git, no secrets,
no JARVIS self-modification, backups), so a mission can never do more than ``dev_patch``.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from actions.proc import ProcResult

from .patching import PatchApplier, parse_patch

MAX_FILES = 10
MAX_DRAFTS = 20


class MissionError(ValueError):
    pass


@dataclass
class Draft:
    mission_id: str
    goal: str
    scope: list[str]
    patch: str
    patch_hash: str
    files: list[str]
    added: int
    removed: int
    created: float
    status: str = "proposed"  # proposed | applied | refused

    def preview(self) -> str:
        return (f"Görev {self.mission_id}: {self.goal}\nDosyalar ({len(self.files)}): {', '.join(self.files)}\n"
                f"+{self.added} / -{self.removed} satır\nYama özeti (sha256): {self.patch_hash}")


@dataclass
class MissionReport:
    mission_id: str
    goal: str
    patch_hash: str
    files: list[str]
    status: str  # passed | failed_rolled_back | failed_kept | cancelled
    baseline_ok: bool | None = None
    after_ok: bool | None = None
    undone: bool = False
    notes: list[str] = field(default_factory=list)

    def text(self) -> str:
        label = {"passed": "Testler geçti", "failed_rolled_back": "Testler başarısız — yama geri alındı",
                 "failed_kept": "Testler başarısız — yama KALDI", "cancelled": "İptal edildi"}.get(self.status, self.status)

        def word(value: bool | None) -> str:
            return "çalışmadı" if value is None else ("geçti" if value else "başarısız")

        lines = [f"{label}. Görev: {self.goal}", f"Yama: {self.patch_hash[:12]}… — {', '.join(self.files)}",
                 f"Önce (baseline): {word(self.baseline_ok)}; sonra: {word(self.after_ok)}"]
        lines += self.notes
        if self.status == "failed_kept":
            lines.append("Geri almak için dev_patch_undo kullanın.")
        return "\n".join(lines)


def _ok(result: ProcResult) -> bool:
    return result.returncode == 0 and not result.timed_out and not result.cancelled


def _norm(path: str) -> str:
    text = str(path).replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/") or "."


def _in_scope(path: str, scope: list[str]) -> bool:
    return any(entry == "." or path == entry or path.startswith(entry + "/") for entry in scope)


class DevMission:
    def __init__(self, applier: PatchApplier, run_tests: Callable[[], ProcResult], *,
                 cancelled: Callable[[], bool] = lambda: False, max_files: int = MAX_FILES,
                 now: Callable[[], float] = time.time) -> None:
        self.applier = applier
        self.run_tests = run_tests
        self.cancelled = cancelled
        self.max_files = max_files
        self.now = now
        self._drafts: dict[str, Draft] = {}

    # ── draft ───────────────────────────────────────────────────────────────
    def propose(self, goal: str, scope: list[str], patch_text: str) -> Draft:
        if not str(goal or "").strip():
            raise MissionError("Görev hedefi boş.")
        entries = [_norm(s) for s in scope or [] if str(s).strip()]
        if not entries:
            raise MissionError("Kapsam (scope) zorunlu: değiştirilebilecek dosya/klasörleri belirtin.")
        patches = parse_patch(patch_text)
        if len(patches) > self.max_files:
            raise MissionError(f"Çok fazla dosya ({len(patches)} > {self.max_files}).")
        files, added, removed = [], 0, 0
        for fp in patches:
            path = _norm(fp.path)
            if path.startswith("/") or ":" in path or ".." in path.split("/"):
                raise MissionError(f"Güvensiz yol: {fp.path}")
            if not _in_scope(path, entries):
                raise MissionError(f"{path} belirtilen kapsamın dışında.")
            files.append(path)
            for _start, body in fp.hunks:
                added += sum(1 for line in body if line.startswith("+"))
                removed += sum(1 for line in body if line.startswith("-"))
        self.applier.apply(patch_text, dry_run=True)  # raises PatchError when it cannot apply
        digest = hashlib.sha256(patch_text.replace("\r\n", "\n").encode("utf-8")).hexdigest()
        draft = Draft(uuid.uuid4().hex[:8], goal.strip(), entries, patch_text, digest, files, added, removed,
                      self.now())
        self._drafts[draft.mission_id] = draft
        while len(self._drafts) > MAX_DRAFTS:
            self._drafts.pop(next(iter(self._drafts)))
        return draft

    def get(self, mission_id: str) -> Draft | None:
        return self._drafts.get(mission_id)

    # ── apply ───────────────────────────────────────────────────────────────
    def _targets(self, draft: Draft) -> dict[Path, str | None]:
        state: dict[Path, str | None] = {}
        for fp in parse_patch(draft.patch):
            target = self.applier.ws.resolve(fp.path, must_exist=False)
            state[target] = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
        return state

    def apply(self, mission_id: str, patch_hash: str, *, rollback_on_fail: bool = True) -> MissionReport:
        draft = self._drafts.get(str(mission_id))
        if draft is None:
            raise MissionError("Bilinmeyen görev.")
        if draft.status != "proposed":
            raise MissionError("Bu taslak zaten işlendi; yeniden uygulanamaz.")
        if str(patch_hash) != draft.patch_hash:
            raise MissionError("Onaylanan yama özeti taslakla uyuşmuyor; hiçbir şey uygulanmadı.")
        report = MissionReport(draft.mission_id, draft.goal, draft.patch_hash, draft.files, "cancelled")
        if self.cancelled():
            report.notes.append("Başlamadan iptal edildi; hiçbir değişiklik yapılmadı.")
            return report
        self.applier.apply(draft.patch, dry_run=True)  # files may have changed since the proposal
        before = self._targets(draft)

        baseline = self.run_tests()
        report.baseline_ok = _ok(baseline)
        if self.cancelled() or baseline.cancelled:
            report.notes.append("Baseline sırasında iptal edildi; yama uygulanmadı.")
            return report

        self.applier.apply(draft.patch)
        draft.status = "applied"
        after = self.run_tests()
        report.after_ok = _ok(after)

        if self.cancelled() or after.cancelled:
            report.status = "cancelled"
        elif report.after_ok:
            report.status = "passed"
            return report
        else:
            report.status = "failed_kept"
            report.notes.append("Zaman aşımı." if after.timed_out else f"Çıkış kodu {after.returncode}.")
        if rollback_on_fail:
            self._rollback(report, before)
        elif report.status == "cancelled":
            report.notes.append("Yama uygulandı ve kaldı (geri alma kapalı).")
        return report

    def _rollback(self, report: MissionReport, before: dict[Path, str | None]) -> None:
        self.applier.undo_last()
        now = {p: (hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None) for p in before}
        report.undone = True
        if now != before:
            report.notes.append("UYARI: geri alma sonrası dosyalar orijinalle birebir eşleşmedi; elle kontrol edin.")
        if report.status == "failed_kept":
            report.status = "failed_rolled_back"
        else:
            report.notes.append("Yama geri alındı.")
