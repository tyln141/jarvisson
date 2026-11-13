"""Process-wide service container (set once by main, read by tools)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .events import EventBus
from .jobs import JobRunner, JobStore, default_data_dir
from .memory_store import MemoryStore
from .models import BudgetManager, LLMClient, ModelRouter
from .orchestrator import Orchestrator
from .planner import Planner
from .policy import default_policy
from .skills import SkillRegistry
from .task_history import TaskHistory
from .tool_registry import ToolRegistry


ADOBE_HINTS = ("premiere", "photoshop", "after_effects", "illustrator", "adobe")


def resource_for_tool(name: str) -> str:
    """Scheduling resource class of a tool (Adobe apps are single-instance)."""
    lowered = name.lower()
    return "adobe" if any(hint in lowered for hint in ADOBE_HINTS) else "default"


@dataclass
class Runtime:
    registry: ToolRegistry
    bus: EventBus
    store: JobStore
    jobs: JobRunner
    budget: BudgetManager
    llm: LLMClient
    memory: MemoryStore
    skills: SkillRegistry
    orchestrator: Orchestrator
    data_dir: Path
    loop: asyncio.AbstractEventLoop | None = None
    tool_executor: Callable[[str, dict], Any] | None = None  # async (name, args) -> str
    state: dict = field(default_factory=lambda: {"active_project": "global"})
    history: Any = None  # TaskHistory (persistent tool-task history), optional

    def run_tool_sync(self, name: str, args: dict, timeout: float = 300) -> str:
        """Called from job threads: run a tool through the full gateway on the Live loop."""
        if self.loop is None or self.tool_executor is None:
            return "Hata: Araç yürütücüsü hazır değil."
        future = asyncio.run_coroutine_threadsafe(self.tool_executor(name, args), self.loop)
        try:
            return str(future.result(timeout=timeout))
        except Exception as exc:
            future.cancel()
            return f"Hata: {type(exc).__name__}: {exc}"

    def close(self) -> None:
        self.jobs.shutdown()
        for resource in (self.store, self.budget, self.memory, self.history):
            if resource is None:
                continue
            try:
                resource.close()
            except Exception:
                pass

    def active_scope(self) -> str:
        project = self.state.get("active_project", "global")
        return "global" if project == "global" else f"project:{project}"


_runtime: Runtime | None = None


def get() -> Runtime:
    if _runtime is None:
        raise RuntimeError("Runtime başlatılmadı.")
    return _runtime


def set_runtime(runtime: Runtime | None) -> None:
    global _runtime
    _runtime = runtime


def build_runtime(registry: ToolRegistry, *, project_dir: Path, data_dir: Path | None = None,
                  api_key_getter: Callable[[], str] | None = None, backend=None,
                  budget_limits: dict | None = None, models: dict | None = None) -> Runtime:
    data_dir = Path(data_dir) if data_dir else default_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    bus = EventBus()
    store = JobStore(data_dir / "jarvis.db")
    store.mark_interrupted()  # anything still queued/running was cut off by the last shutdown
    jobs = JobRunner(store, bus)
    budget = BudgetManager(data_dir / "jarvis.db", budget_limits, bus)
    llm = LLMClient(ModelRouter(models), budget, backend=backend, api_key_getter=api_key_getter)
    memory = MemoryStore(data_dir / "memory.db")
    tool_risks = {n: registry.get(n).risk_level for n in registry.names()}
    skills = SkillRegistry(project_dir / "skills", data_dir / "skills_trust.json", tool_risks)
    runtime = Runtime(registry, bus, store, jobs, budget, llm, memory, skills, None, data_dir)  # type: ignore[arg-type]
    runtime.history = TaskHistory(data_dir / "jarvis.db")

    policy = default_policy()

    def needs_approval(tool: str, args: dict) -> bool:
        # Forecast only: the gateway still decides (taint, approvals) at call time.
        return policy.evaluate(registry.get(tool), args, consume=False).action != "allow"

    def planner_factory(task_id: str) -> Planner:
        return Planner(registry, lambda prompt: llm.generate("plan", prompt, task_id=task_id),
                       approval_check=needs_approval, resource_of=resource_for_tool)

    from . import grants as grants_mod
    grants_mod.revoke_on_finish(bus, grants_mod.shared())

    runtime.orchestrator = Orchestrator(
        jobs, planner_factory, runtime.run_tool_sync, memory=memory, skills=skills,
        is_idempotent=lambda tool: registry.get(tool).risk_level == "read",
        active_scope=runtime.active_scope, bus=bus,
    )
    return runtime
