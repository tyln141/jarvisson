"""First working Agent Core facade over the tool gateway and task ledger."""

from __future__ import annotations

from typing import Any

from .task_manager import TaskManager
from .tool_gateway import ToolGateway
from .tool_registry import ToolRegistry


class AgentCore:
    def __init__(self, registry: ToolRegistry, shutdown_event) -> None:
        self.task_manager = TaskManager()
        self.gateway = ToolGateway(registry, self.task_manager, shutdown_event)

    def begin_tool(self, name: str, args: dict[str, Any] | None = None) -> str:
        return self.gateway.begin(name, args)

    def finish_tool(self, task_id: str, result: Any, error: Exception | None = None) -> None:
        self.gateway.finish(task_id, result, error)

    def cancel_running_tools(self, reason: str = "Acil durdurma") -> int:
        return self.gateway.cancel_running(reason)
