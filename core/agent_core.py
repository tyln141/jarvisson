"""Agent Core facade over the tool gateway, policy, approvals and task ledger."""

from __future__ import annotations

from typing import Any

from . import features
from .approvals import ApprovalBroker, Requester
from .audit import AuditLog
from .policy import PolicyEngine
from .task_manager import TaskManager
from .tool_gateway import Admission, ToolGateway
from .tool_registry import ToolRegistry


class AgentCore:
    def __init__(
        self,
        registry: ToolRegistry,
        shutdown_event,
        *,
        approval_requester: Requester | None = None,
        audit: AuditLog | None = None,
        policy: PolicyEngine | None = None,
    ) -> None:
        self.task_manager = TaskManager()
        self.audit = audit or AuditLog(enabled=features.is_enabled("audit_log"))
        self.policy = policy or PolicyEngine(enforce=features.is_enabled("policy_enforce"))
        self.broker = ApprovalBroker(approval_requester)
        self.gateway = ToolGateway(
            registry,
            self.task_manager,
            shutdown_event,
            policy=self.policy,
            broker=self.broker,
            audit=self.audit,
        )

    # Preferred entry: validation + policy + approval + ledger + audit.
    async def admit_tool(self, name: str, args: dict[str, Any] | None = None) -> Admission:
        return await self.gateway.admit(name, args)

    # Legacy synchronous entry (no policy).
    def begin_tool(self, name: str, args: dict[str, Any] | None = None) -> str:
        return self.gateway.begin(name, args)

    def finish_tool(self, task_id: str, result: Any, error: Exception | None = None) -> None:
        self.gateway.finish(task_id, result, error)

    def new_user_turn(self) -> None:
        """Call when the user speaks/types: untrusted-content taint is cleared."""
        self.gateway.new_user_turn()

    def cancel_running_tools(self, reason: str = "Acil durdurma") -> int:
        return self.gateway.cancel_running(reason)
