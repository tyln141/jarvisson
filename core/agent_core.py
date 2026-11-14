"""Agent Core facade over the tool gateway, policy, approvals and task ledger."""

from __future__ import annotations

from typing import Any

from . import features
from .approvals import ApprovalBroker, Requester
from .audit import AuditLog
from .policy import PolicyEngine, default_policy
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
        self.policy = policy or default_policy()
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

    def record_user_action(
        self,
        tool: str,
        args: dict[str, Any],
        ok: bool,
        detail: str = "",
        source: str = "hud",
    ) -> None:
        """Audit an action the user performed directly (e.g. HUD folder picker).

        The user's own selection is the approval, so no prompt is raised; the
        guard of the underlying engine still applies.
        """
        try:
            risk = self.gateway.registry.get(tool).risk_level
        except Exception:
            risk = "unknown"
        self.audit.record(
            "user_action", tool=tool, source=source, risk=risk, ok=bool(ok),
            args=args, detail=detail[:200],
        )

    def mark_untrusted(self, reason: str = "") -> None:
        self.gateway.mark_untrusted(reason)

    def new_user_turn(self) -> None:
        """Call when the user speaks/types: untrusted-content taint is cleared."""
        self.gateway.new_user_turn()

    def cancel_running_tools(self, reason: str = "Acil durdurma") -> int:
        return self.gateway.cancel_running(reason)
