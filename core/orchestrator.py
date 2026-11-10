"""Orchestrator: user goal -> plan -> executed job (background, cancellable)."""

from __future__ import annotations

from typing import Callable

from .events import EventBus
from .executor import Executor
from .jobs import JobContext, JobRunner
from .memory_store import MemoryStore
from .planner import Planner
from .skills import SkillRegistry


class Orchestrator:
    def __init__(
        self,
        runner: JobRunner,
        planner_factory: Callable[[str], Planner],
        run_tool: Callable[[str, dict], str],
        *,
        memory: MemoryStore | None = None,
        skills: SkillRegistry | None = None,
        is_idempotent: Callable[[str], bool] = lambda _t: False,
        active_scope: Callable[[], str] = lambda: "global",
        bus: EventBus | None = None,
    ) -> None:
        self.runner = runner
        self.planner_factory = planner_factory
        self.run_tool = run_tool
        self.memory = memory
        self.skills = skills
        self.is_idempotent = is_idempotent
        self.active_scope = active_scope
        self.bus = bus or runner.bus
        runner.register_kind("goal", self._run_goal)

    def submit_goal(self, goal: str, *, priority: int = 5, resource: str = "default") -> str:
        return self.runner.submit("goal", goal, {}, priority=priority, resource=resource)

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
        planner = self.planner_factory(ctx.id)
        ctx.progress("Plan hazırlanıyor", 0.02)
        plan = planner.plan(ctx.goal, self._context(ctx.goal))
        ctx.checkpoint({"plan": [{"tool": s.tool, "args": s.args} for s in plan.steps]})
        executor = Executor(self.run_tool, planner=planner, is_idempotent=self.is_idempotent, bus=self.bus)
        result = executor.run(plan, should_stop=ctx.cancel.is_set,
                              progress=lambda msg, frac: ctx.progress(msg, 0.05 + 0.9 * frac))
        if self.memory:
            try:
                self.memory.put(self.active_scope(), f"task/{ctx.id}", f"{ctx.goal[:120]} → {result.summary[:300]}",
                                kind="task", source="agent", ttl_days=30)
            except ValueError:
                pass
        if ctx.cancel.is_set():
            return "İptal edildi."
        if not result.ok:
            raise RuntimeError(result.summary)
        return result.summary
