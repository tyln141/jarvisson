"""Orchestrator: user goal -> plan -> executed job (background, cancellable, recoverable).

Coordinates Planner, Executor, the persistent JobRunner and the ToolGateway (through
``run_tool``). The lifecycle phase, plan, finished step outputs and in-flight steps are
checkpointed after every change, so an interrupted goal resumes without re-planning and
without silently repeating a step that may already have had an effect.

WAITING_APPROVAL is *predicted* from the policy forecast stored on the step
(``needs_approval``); the actual prompt is raised inside the gateway.
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from .events import EventBus
from .executor import Executor
from .jobs import JobContext, JobRunner
from .lifecycle import TaskLifecycle, TaskState, is_recoverable, state_of_job
from .memory_store import MemoryStore
from .planner import Plan, PlanError, PlannerLike, Step
from .skills import SkillRegistry

DEFAULT_RESOURCE_LIMITS = {"adobe": 1, "gpu": 1}
OUTPUT_KEEP = 500


def plan_to_json(plan: Plan) -> list[dict[str, Any]]:
    return [{"id": s.id, "tool": s.tool, "args": s.args, "depends_on": list(s.depends_on or []),
             "expect": s.expect, "resource": s.resource, "needs_approval": s.needs_approval}
            for s in plan.steps]


def plan_from_json(goal: str, data: Any) -> Plan | None:
    """None when the checkpoint is missing or unusable (caller plans from scratch)."""
    if not isinstance(data, list) or not data:
        return None
    try:
        steps = [Step(str(d["tool"]), dict(d.get("args") or {}), str(d.get("expect", "")),
                      str(d["id"]), list(d.get("depends_on") or []),
                      str(d.get("resource", "default")), bool(d.get("needs_approval")))
                 for d in data]
        return Plan(goal, steps)
    except (KeyError, TypeError, ValueError, PlanError):
        return None


class Orchestrator:
    def __init__(
        self,
        runner: JobRunner,
        planner_factory: Callable[[str], PlannerLike],
        run_tool: Callable[[str, dict], str],
        *,
        memory: MemoryStore | None = None,
        skills: SkillRegistry | None = None,
        is_idempotent: Callable[[str], bool] = lambda _t: False,
        active_scope: Callable[[], str] = lambda: "global",
        bus: EventBus | None = None,
        max_parallel: int = 3,
        resource_limits: dict[str, int] | None = None,
    ) -> None:
        self.runner = runner
        self.planner_factory = planner_factory
        self.run_tool = run_tool
        self.memory = memory
        self.skills = skills
        self.is_idempotent = is_idempotent
        self.active_scope = active_scope
        self.bus = bus or runner.bus
        self.max_parallel = max_parallel
        self.resource_limits = dict(DEFAULT_RESOURCE_LIMITS, **(resource_limits or {}))
        self._gates: dict[str, threading.Event] = {}  # set = running, clear = paused
        self._gates_lock = threading.Lock()
        runner.register_kind("goal", self._run_goal)

    # ── public task API ─────────────────────────────────────────────────────
    def submit_goal(self, goal: str, *, priority: int = 5, resource: str = "default") -> str:
        return self.runner.submit("goal", goal, {}, priority=priority, resource=resource)

    def cancel(self, job_id: str, reason: str = "Kullanıcı iptal etti") -> bool:
        return self.runner.cancel(job_id, reason)

    def _goal_job(self, job_id: str) -> dict | None:
        job = self.runner.store.get(job_id)
        return job if job and job.get("kind") == "goal" else None

    def status(self, job_id: str) -> dict | None:
        job = self._goal_job(job_id)
        if job is None:
            return None
        data = _load(job.get("checkpoint"))
        plan: Any = data.get("plan")
        done: Any = data.get("done")
        plan = plan if isinstance(plan, list) else []
        done = done if isinstance(done, dict) else {}
        return {"id": job["id"], "goal": job["goal"], "status": job["status"],
                "state": state_of_job(job).value, "paused": self.is_paused(job["id"]),
                "progress": job.get("progress", 0.0),
                "message": job.get("message", ""), "recoverable": is_recoverable(job),
                "steps_done": len(done), "steps_total": len(plan)}

    def history(self, limit: int = 50) -> list[dict]:
        jobs = [j for j in self.runner.store.list(limit=limit) if j.get("kind") == "goal"]
        return [s for s in (self.status(j["id"]) for j in jobs) if s]

    def recoverable(self) -> list[dict]:
        return [j for j in self.runner.store.list("interrupted") if j.get("kind") == "goal"]

    def _gate(self, job_id: str) -> threading.Event:
        with self._gates_lock:
            gate = self._gates.get(job_id)
            if gate is None:
                gate = self._gates[job_id] = threading.Event()
                gate.set()
            return gate

    def is_paused(self, job_id: str) -> bool:
        with self._gates_lock:
            gate = self._gates.get(job_id)
        return gate is not None and not gate.is_set()

    def pause(self, job_id: str) -> bool:
        """Hold a running goal before its next batch (steps already running finish)."""
        job = self._goal_job(job_id)
        if not job or job["status"] != "running":
            return False
        self._gate(job_id).clear()
        return True

    def resume(self, job_id: str) -> bool:
        """User-initiated: un-pause a paused goal, or restart an interrupted one (once)."""
        job = self._goal_job(job_id)
        if not job:
            return False
        if job["status"] == "running":
            if not self.is_paused(job_id):
                return False
            self._gate(job_id).set()
            return True
        return bool(is_recoverable(job) and self.runner.resume(job_id))

    def stats(self) -> dict[str, int]:
        counts = {"queued": 0, "running": 0, "paused": 0, "completed": 0, "failed": 0,
                  "cancelled": 0, "interrupted": 0}
        for job in self.runner.store.list(limit=500):
            if job.get("kind") != "goal":
                continue
            status = job["status"]
            counts[status] = counts.get(status, 0) + 1
            if status == "running" and self.is_paused(job["id"]):
                counts["paused"] += 1
        return counts

    # ── internals ───────────────────────────────────────────────────────────
    def _context(self, goal: str) -> str:
        parts = []
        if self.memory:
            scopes = ("global",) if self.active_scope() == "global" else ("global", self.active_scope())
            text = self.memory.context_for(goal, scopes, max_chars=800)
            if text:
                parts.append(text)
        if self.skills:
            names = self.skills.match(goal)
            if names:
                parts.append("İlgili skill'ler: " + ", ".join(names) + " (use_skill ile yüklenebilir)")
        return "\n".join(parts)

    def _run_goal(self, ctx: JobContext) -> str:
        saved = ctx.checkpoint_data if isinstance(ctx.checkpoint_data, dict) else {}
        plan = plan_from_json(ctx.goal, saved.get("plan"))
        resumed = plan is not None
        done: dict[str, str] = (
            {str(k): str(v) for k, v in saved["done"].items()}
            if resumed and isinstance(saved.get("done"), dict) else {})
        inflight: list[str] = (
            [str(i) for i in saved["inflight"]]
            if resumed and isinstance(saved.get("inflight"), list) else [])
        state: dict[str, Any] = {"phase": TaskState.PENDING.value, "plan": [], "done": done,
                                 "inflight": [], "replans": int(saved.get("replans") or 0)}
        lock = threading.Lock()
        gate = self._gate(ctx.id)

        def save() -> None:
            with lock:
                ctx.checkpoint(dict(state, done=dict(done), inflight=list(state["inflight"])))

        def changed(_old: TaskState, new: TaskState) -> None:
            state["phase"] = new.value
            save()

        life = TaskLifecycle(on_change=changed)
        planner: PlannerLike | None = None
        try:
            if plan is None:
                planner = self.planner_factory(ctx.id)
                life.transition(TaskState.PLANNING)
                ctx.progress("Plan hazırlanıyor", 0.02)
                plan = planner.plan(ctx.goal, self._context(ctx.goal))
            else:
                planner = self.planner_factory(ctx.id)
                self._check_inflight(plan, inflight)
                ctx.progress("Kesilen görev kaldığı yerden sürüyor", 0.02)
            state["plan"] = plan_to_json(plan)
            life.transition(TaskState.RUNNING)

            def on_event(kind: str, step: Step, output: str | None = None) -> None:
                if kind == "start":
                    state["inflight"] = [*state["inflight"], step.id]
                    if step.needs_approval:
                        life.try_transition(TaskState.WAITING_APPROVAL)
                else:
                    state["inflight"] = [i for i in state["inflight"] if i != step.id]
                    if kind == "done":
                        done[step.id] = str(output or "")[:OUTPUT_KEEP]
                    life.try_transition(TaskState.RUNNING)
                save()

            def on_replan(new_plan: Plan) -> None:
                state["replans"] += 1
                state["plan"] = plan_to_json(new_plan)
                life.try_transition(TaskState.PLANNING)
                life.try_transition(TaskState.RUNNING)

            executor = Executor(
                self.run_tool, planner=planner, is_idempotent=self.is_idempotent, bus=self.bus,
                max_parallel=self.max_parallel, resource_limits=self.resource_limits)
            result = executor.run(
                plan, should_stop=ctx.cancel.is_set,
                progress=lambda msg, frac: ctx.progress(msg, 0.05 + 0.9 * frac),
                completed=done, on_event=on_event, on_replan=on_replan, pause_gate=gate)
        except BaseException:
            life.try_transition(TaskState.CANCELLED if ctx.cancel.is_set() else TaskState.FAILED)
            raise
        finally:
            with self._gates_lock:
                self._gates.pop(ctx.id, None)

        self._remember(ctx, result.summary)
        if ctx.cancel.is_set():
            life.try_transition(TaskState.CANCELLED)
            return "İptal edildi."
        if not result.ok:
            life.try_transition(TaskState.FAILED)
            raise RuntimeError(result.summary)
        life.try_transition(TaskState.COMPLETED)
        return result.summary

    def _check_inflight(self, plan: Plan, inflight: list[str]) -> None:
        by_id = {s.id: s for s in plan.steps}
        for step_id in inflight:
            step = by_id.get(step_id)
            if step is not None and not self.is_idempotent(step.tool):
                raise RuntimeError(
                    f"'{step.tool}' adımı kesilme anında çalışıyordu; işlem yarıda kaldı ve "
                    "etkisi bilinmiyor. Otomatik tekrar çalıştırılmadı; gerekirse hedefi yeniden gönderin.")

    def _remember(self, ctx: JobContext, summary: str) -> None:
        if not self.memory:
            return
        try:
            from .redaction import mask_secrets
            self.memory.put(self.active_scope(), f"task/{ctx.id}",
                            mask_secrets(f"{ctx.goal[:120]} → {summary[:300]}"),
                            kind="task", source="agent", ttl_days=30)
        except ValueError:
            pass


def _load(text: Any) -> dict:
    import json
    try:
        data = json.loads(text or "{}")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}
