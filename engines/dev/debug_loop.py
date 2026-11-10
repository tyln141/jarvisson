"""Bounded test -> fix -> re-test loop.

The fix proposer (an LLM in production, a fake in tests) only returns a unified diff;
the diff goes through the same guarded PatchApplier as any other patch.  The loop
stops on: success, no proposal, patch rejected, identical failure twice (no progress),
or the iteration cap (hard maximum 5).  Every applied patch stays undoable.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Callable

from actions.proc import ProcResult

HARD_MAX_ITERATIONS = 5


@dataclass
class LoopReport:
    success: bool
    reason: str
    iterations: int
    patches_applied: int = 0
    log: list[str] = field(default_factory=list)

    def text(self) -> str:
        head = f"{'BAŞARILI' if self.success else 'DURDU'}: {self.reason} ({self.iterations} deneme, {self.patches_applied} yama)"
        return head + "\n" + "\n".join(self.log[-12:])


def failure_signature(result: ProcResult) -> str:
    text = re.sub(r"\d+(\.\d+)?s\b|0x[0-9a-f]+|\bline \d+\b", "", (result.stdout + result.stderr).lower())
    return hashlib.sha1(text[-2000:].encode("utf-8", "replace")).hexdigest()


def run_loop(run_tests: Callable[[], ProcResult], propose: Callable[[str], str], apply_patch: Callable[[str], list[str]],
             *, max_iterations: int = 3, cancelled: Callable[[], bool] = lambda: False) -> LoopReport:
    limit = max(1, min(int(max_iterations), HARD_MAX_ITERATIONS))
    report = LoopReport(False, "", 0)
    last_sig = None
    for attempt in range(1, limit + 1):
        if cancelled():
            report.reason = "iptal edildi"
            return report
        report.iterations = attempt
        result = run_tests()
        if result.cancelled:
            report.reason = "iptal edildi"
            return report
        if result.timed_out:
            report.reason = "testler zaman aşımına uğradı"
            return report
        if result.returncode == 0:
            report.success, report.reason = True, "testler geçti"
            return report
        sig = failure_signature(result)
        report.log.append(f"#{attempt}: test başarısız (çıkış {result.returncode})")
        if sig == last_sig:
            report.reason = "aynı hata tekrarlandı (ilerleme yok)"
            return report
        last_sig = sig
        if attempt == limit:
            report.reason = "deneme sınırına ulaşıldı"
            return report
        patch = (propose((result.stdout + "\n" + result.stderr)[-6000:]) or "").strip()
        if not patch:
            report.reason = "düzeltme önerisi üretilemedi"
            return report
        try:
            applied = apply_patch(patch)
        except ValueError as exc:
            report.reason = f"yama reddedildi: {exc}"
            return report
        report.patches_applied += 1
        report.log.append(f"#{attempt}: yama uygulandı ({len(applied)} kayıt)")
    report.reason = "deneme sınırına ulaşıldı"
    return report
