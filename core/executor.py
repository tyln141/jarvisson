"""Plan executor: dependency-aware scheduling with self-correction.

Scheduling: every round runs the *ready* steps (all dependencies done) as one batch.
A batch is capped by ``max_parallel`` and per-resource limits; a step that needs user
approval always runs alone so approvals never stack. A single-step batch runs inline in
the calling thread (ambient cancellation intact); larger batches use short-lived worker
threads that inherit the caller's context.

Failure policy:
* transient error + idempotent tool -> retry (bounded, exponential backoff)
* bad input / unmet expectation     -> replan (bounded by ``max_replans``)
* denied by policy/user             -> stop (never retried, never replanned)
* anything else                     -> stop and report
Side-effecting (non-idempotent) tools are never auto-retried. ``max_total_steps`` bounds
all work in one run, so no combination of retries/replans can loop forever.

Cancellation: once ``should_stop`` is true no result of the running batch is recorded.
"""

from __future__ import annotations

import contextlib
import contextvars
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from .events import EventBus
from .planner import Plan, PlanError, ReplannerLike, Step
from .results import classify_error, is_failure

EventHook = Callable[..., None]


class StepAborted(Exception):
    pass


@dataclass
class ExecutionResult:
    ok: bool
    outputs: list[str] = field(default_factory=list)
    summary: str = ""
    replans: int = 0
    retries: int = 0
    step_outputs: dict[str, str] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


class Executor:
    def __init__(
        self,
        run_tool: Callable[[str, dict], str],
        *,
        planner: ReplannerLike | None = None,
        is_idempotent: Callable[[str], bool] = lambda _tool: False,
        bus: EventBus | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 2,
        max_replans: int = 1,
        max_parallel: int = 1,
        resource_limits: dict[str, int] | None = None,
        max_total_steps: int = 32,
    ) -> None:
        self.run_tool = run_tool
        self.planner = planner
        self.is_idempotent = is_idempotent
        self.bus = bus or EventBus()
        self.sleep = sleep
        self.max_retries = max_retries
        self.max_replans = max_replans
        self.max_parallel = max(1, int(max_parallel))
        self.resource_limits = dict(resource_limits or {})
        self.max_total_steps = max_total_steps
        self._lock = threading.Lock()
        self._retries = 0

    # ── one tool call ───────────────────────────────────────────────────────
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
                with self._lock:
                    self._retries += 1
                self.sleep(0.5 * 2 ** (attempt - 1))
                continue
            return output, kind

    # ── batching ────────────────────────────────────────────────────────────
    def _pick_batch(self, ready: list[Step]) -> list[Step]:
        batch: list[Step] = []
        used: dict[str, int] = {}
        for step in ready:
            if len(batch) >= self.max_parallel:
                break
            if step.needs_approval:
                if not batch:
                    return [step]  # approvals are serial: one prompt at a time
                continue
            limit = self.resource_limits.get(step.resource)
            if limit is not None and used.get(step.resource, 0) >= max(1, limit):
                continue
            batch.append(step)
            used[step.resource] = used.get(step.resource, 0) + 1
        return batch or [ready[0]]

    def _run_batch(self, batch: list[Step]) -> list[tuple[Step, str, str]]:
        if len(batch) == 1:
            output, kind = self._call(batch[0].tool, batch[0].args)
            return [(batch[0], output, kind)]
        with ThreadPoolExecutor(max_workers=len(batch), thread_name_prefix="step") as pool:
            futures = [
                (step, pool.submit(contextvars.copy_context().run, self._call,
                                   step.tool, step.args))
                for step in batch
            ]
            outcomes = []
            for step, future in futures:
                try:
                    output, kind = future.result()
                except Exception as exc:  # run_tool must not raise, but never lose a step
                    output, kind = f"Hata: {type(exc).__name__}", "fatal"
                outcomes.append((step, output, kind))
        return outcomes

    # ── replanning ──────────────────────────────────────────────────────────
    @staticmethod
    def _merge_replan(plan: Plan, done: dict[str, str], revised: Plan, round_no: int) -> Plan:
        kept = [s for s in plan.steps if s.id in done]
        rename = {s.id: f"r{round_no}_{s.id}" for s in revised.steps}
        fresh = [
            Step(s.tool, s.args, s.expect, rename[s.id],
                 [rename[d] for d in (s.depends_on or [])], s.resource, s.needs_approval)
            for s in revised.steps
        ]
        return Plan(plan.goal, kept + fresh)

    # ── main loop ───────────────────────────────────────────────────────────
    def run(self, plan: Plan, *, should_stop: Callable[[], bool] = lambda: False,
            progress: Callable[[str, float], None] | None = None,
            completed: dict[str, str] | None = None,
            on_event: EventHook | None = None,
            on_replan: Callable[[Plan], None] | None = None,
            pause_gate: threading.Event | None = None) -> ExecutionResult:
        result = ExecutionResult(ok=False)
        done: dict[str, str] = dict(completed or {})
        failed: set[str] = set()
        executed = 0
        self._retries = 0

        def emit(kind: str, step: Step, output: str | None = None) -> None:
            if on_event is not None:
                with contextlib.suppress(Exception):  # an observer must never break execution
                    on_event(kind, step, output)

        def finish(summary: str) -> ExecutionResult:
            result.summary = summary
            result.step_outputs = dict(done)
            result.retries = self._retries
            result.skipped = [s.id for s in plan.steps if s.id not in done and s.id not in failed]
            return result

        while True:
            if should_stop():
                return finish("İptal edildi.")
            while pause_gate is not None and not pause_gate.is_set():
                if should_stop():  # cancel always wins over pause
                    return finish("İptal edildi.")
                pause_gate.wait(0.05)
            ready = plan.ready(set(done), set(done) | failed)
            if not ready:
                break
            batch = self._pick_batch(ready)
            executed += len(batch)
            if executed > self.max_total_steps:
                return finish(f"Toplam adım üst sınırı aşıldı ({self.max_total_steps}).")
            total = max(1, len(plan.steps))
            if progress:
                progress(f"{len(done) + 1}/{len(plan.steps)}: {batch[0].tool}", len(done) / total)
            for step in batch:
                self.bus.publish("plan.step", goal=plan.goal, index=len(done), tool=step.tool,
                                 step_id=step.id)
                emit("start", step)

            outcomes = self._run_batch(batch)
            if should_stop():  # late results of a cancelled run are discarded, not recorded
                return finish("İptal edildi.")

            problems: list[tuple[Step, str, str]] = []
            for step, output, kind in outcomes:
                if not kind and step.expect and step.expect.lower() not in output.lower():
                    kind = "bad_input"
                    output = f"Beklenen sonuç doğrulanamadı ('{step.expect}'): {output[:150]}"
                if kind:
                    failed.add(step.id)
                    emit("failed", step, output)
                    problems.append((step, output, kind))
                else:
                    done[step.id] = output
                    result.outputs.append(output)
                    emit("done", step, output)
            if not problems:
                continue

            step, output, kind = problems[0]
            if kind == "bad_input" and self.planner and result.replans < self.max_replans:
                result.replans += 1
                try:
                    revised = self.planner.replan(
                        plan.goal, [f"{plan.steps[i].tool} ✓" for i in range(len(plan.steps))
                                    if plan.steps[i].id in done], step.tool, output)
                    plan = self._merge_replan(plan, done, revised, result.replans)
                except PlanError as exc:
                    return finish(f"Yeniden planlama başarısız: {exc}")
                failed.clear()
                if on_replan is not None:
                    with contextlib.suppress(Exception):
                        on_replan(plan)
                continue
            for _problem in problems:
                result.outputs.append(_problem[1])
            return finish(f"{step.tool} adımı başarısız ({kind}): {output[:200]}")

        if len(done) < len(plan.steps):  # nothing ready yet steps remain: unreachable graph
            return finish("Plan tamamlanamadı: çalıştırılabilir adım kalmadı.")
        result.ok = True
        last = result.outputs[-1][:300] if result.outputs else ""
        return finish(f"{len(plan.steps)} adım tamamlandı. Son çıktı: {last}")
