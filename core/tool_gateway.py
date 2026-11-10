"""Execution gate shared by the existing tool dispatcher and Agent Core."""

from __future__ import annotations

import threading
from typing import Any

from .task_manager import TaskManager
from .tool_registry import ToolRegistry, ToolRegistryError


class ToolGatewayError(RuntimeError):
    """Raised when a tool cannot enter the execution gateway."""


class ToolGateway:
    def __init__(
        self,
        registry: ToolRegistry,
        task_manager: TaskManager,
        shutdown_event: threading.Event,
    ) -> None:
        self.registry = registry
        self.task_manager = task_manager
        self.shutdown_event = shutdown_event

    def begin(self, name: str, args: dict[str, Any] | None = None) -> str:
        if self.shutdown_event.is_set():
            raise ToolGatewayError("JARVIS kapanıyor; yeni araç çağrısı kabul edilmiyor.")
        try:
            self.registry.validate(name, args)
        except ToolRegistryError as exc:
            raise ToolGatewayError(str(exc)) from exc
        return self.task_manager.start(name, args)

    def finish(self, task_id: str, result: Any, error: Exception | None = None) -> None:
        if error is not None:
            self.task_manager.finish(task_id, status="failed", error=str(error))
            return
        text = str(result or "").strip().lower()
        status = "failed" if text.startswith(("hata:", "error:", "güvenlik:")) else "completed"
        self.task_manager.finish(task_id, status=status, error=str(result) if status == "failed" else "")

    def cancel_running(self, reason: str = "Acil durdurma") -> int:
        return self.task_manager.cancel_running(reason)
