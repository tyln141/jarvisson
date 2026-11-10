"""Plan executor with self-correction.

Policy:
* transient error + idempotent tool -> retry (bounded, exponential backoff)
* bad input / unmet expectation     -> ONE replan per run
* denied by policy/user             -> stop (never retried, never replanned)
* anything else                     -> stop and report
Side-effecting (non-idempotent) tools are never auto-retried.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .events import EventBus
from .planner import Plan, PlanError, Planner
from .results import classify_error, is_failure


class StepAborted(Exception):
    pass


@dataclass
class ExecutionResult:
    ok: bool
    outputs: list[str] = field(default_factory=list)
    summary: str = ""
    replans: int = 0


class Executor:
    def __init__(
        self,
        run_tool: Callable[[str, dict], str],
        *,
        planner: Planner | None = None,
        is_idempotent: Callable[[str], bool] = lambda _tool: False,
        bus: EventBus | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 2,
        max_replans: int = 1,
    ) -> None:
        self.run_tool = run_tool
        self.planner = planner
        self.is_idempotent = is_idempotent
        self.bus = bus or EventBus()
        self.sleep = sleep
        self.max_retries = max_retries
        self.max_replans = max_replans

    def _call(self, tool: str, args: dict) -> tuple[str, str]:
        """-> (output, error_kind or ''), retrying transient failures when safe."""
        attempt = 0
        while True:
            output = str(self.run_tool(tool, args))
            if not is_failure(output):
                return output, ""
            kind = classify_error(output)
            if kind == "transient" and self.is_idempotent(tool) and attempt < self.max_retries:
                attempt += 1
                self.sleep(0.5 * 2 ** (attempt - 1))
                continue
            return output, kind

    def run(self, plan: Plan, *, should_stop: Callable[[], bool] = lambda: False,
            progress: Callable[[str, float], None] | None = None) -> ExecutionResult:
        result = ExecutionResult(ok=False)
        done: list[str] = []
        steps = list(plan.steps)
        index = 0
        total = max(1, len(steps))
        while index < len(steps):
            if should_stop():
                result.summary = "İptal edildi."
                return result
            step = steps[index]
            if progress:
                progress(f"{index + 1}/{len(steps)}: {step.tool}", index / total)
            self.bus.publish("plan.step", goal=plan.goal, index=index, tool=step.tool)
            output, kind = self._call(step.tool, step.args)
            if not kind and step.expect and step.expect.lower() not in output.lower():
                kind = "bad_input"
                output = f"Beklenen sonuç doğrulanamadı ('{step.expect}'): {output[:150]}"
            if kind:
                if kind in ("bad_input",) and self.planner and result.replans < self.max_replans:
                    result.replans += 1
                    try:
                        revised = self.planner.replan(plan.goal, done, step.tool, output)
                    except PlanError as exc:
                        result.summary = f"Yeniden planlama başarısız: {exc}"
                        return result
                    steps = steps[:index] + revised.steps
                    total = max(1, len(steps))
                    continue
                result.outputs.append(output)
                result.summary = f"{step.tool} adımı başarısız ({kind}): {output[:200]}"
                return result
            result.outputs.append(output)
            done.append(f"{step.tool} ✓")
            index += 1
        result.ok = True
        result.summary = f"{len(steps)} adım tamamlandı. Son çıktı: {result.outputs[-1][:300] if result.outputs else ''}"
        return result
