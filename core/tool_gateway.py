"""The single gate every tool call passes through.

``admit`` = shutdown check -> argument normalization/validation -> policy ->
(optional HUD approval) -> task ledger entry -> audit record.  ``begin`` is
the legacy synchronous entry (validation + ledger only, no policy) kept for
backward compatibility; production code must use ``admit``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from .approvals import ApprovalBroker, ApprovalRequest
from .audit import AuditLog
from .policy import Decision, PolicyEngine
from .results import is_failure
from .task_manager import TaskManager
from .tool_registry import ToolRegistry, ToolRegistryError


class ToolGatewayError(RuntimeError):
    """Raised when a tool cannot enter the execution gateway."""


@dataclass(frozen=True)
class Admission:
    task_id: str
    args: dict[str, Any]
    decision: Decision


class ToolGateway:
    def __init__(
        self,
        registry: ToolRegistry,
        task_manager: TaskManager,
        shutdown_event: threading.Event,
        *,
        policy: PolicyEngine | None = None,
        broker: ApprovalBroker | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        self.registry = registry
        self.task_manager = task_manager
        self.shutdown_event = shutdown_event
        self.policy = policy or PolicyEngine()
        self.broker = broker or ApprovalBroker()
        self.audit = audit or AuditLog(enabled=False)
        self._tainted = False
        self._taint_lock = threading.Lock()

    # ── taint (untrusted content seen since the last user turn) ─────────────
    @property
    def tainted(self) -> bool:
        with self._taint_lock:
            return self._tainted

    def new_user_turn(self) -> None:
        with self._taint_lock:
            self._tainted = False

    def _mark_tainted(self) -> None:
        with self._taint_lock:
            self._tainted = True

    def mark_untrusted(self, reason: str = "") -> None:
        """Untrusted content (e.g. an attached file) entered the model context.

        Write calls ask for approval until the next user turn.
        """
        self._mark_tainted()
        self.audit.record("untrusted_input", reason=reason)

    # ── admission ───────────────────────────────────────────────────────────
    def begin(self, name: str, args: dict[str, Any] | None = None) -> str:
        """Legacy: validate + ledger only (no policy, no approval)."""
        if self.shutdown_event.is_set():
            raise ToolGatewayError("JARVIS kapanıyor; yeni araç çağrısı kabul edilmiyor.")
        try:
            self.registry.validate(name, args)
        except ToolRegistryError as exc:
            raise ToolGatewayError(str(exc)) from exc
        return self.task_manager.start(name, args)

    async def admit(self, name: str, args: dict[str, Any] | None = None) -> Admission:
        if self.shutdown_event.is_set():
            self.audit.record("tool_rejected", tool=name, reason="shutdown")
            raise ToolGatewayError("JARVIS kapanıyor; yeni araç çağrısı kabul edilmiyor.")
        try:
            clean = self.registry.coerce_args(name, args)
            spec = self.registry.validate(name, clean)
        except ToolRegistryError as exc:
            self.audit.record("tool_rejected", tool=name, reason=str(exc), args=args)
            raise ToolGatewayError(str(exc)) from exc

        decision = self.policy.evaluate(spec, clean, tainted=self.tainted)
        self.audit.record(
            "policy", tool=name, risk=decision.risk, action=decision.action,
            reason=decision.reason, args=clean, tainted=self.tainted,
        )

        if decision.action == "deny":
            raise ToolGatewayError(f"Politika engelledi: {decision.reason}")
        if decision.action == "confirm":
            request = ApprovalRequest(
                tool=name,
                risk=decision.risk,
                title=f"Onay gerekli: {name}",
                detail=_describe(name, clean, decision.reason),
            )
            approved = await self.broker.request(request)
            outcome = self.broker.pop_reason(request.request_id)
            self.audit.record(
                "approval", tool=name, request_id=request.request_id,
                approved=approved, outcome=outcome,
            )
            if not approved:
                raise ToolGatewayError(
                    "Kullanıcı onaylamadı veya onay zaman aşımına uğradı; "
                    "işlem yapılmadı. Onay yalnızca HUD'daki ONAYLA düğmesine "
                    "basılarak verilir; sesli 'evet' geçerli değildir. "
                    "Kullanıcıya düğmeye basması gerektiğini söyle ve işlemi "
                    "kendiliğinden tekrar deneme."
                )

        if decision.grant_id:
            self.audit.record("grant_used", tool=name, grant_id=decision.grant_id)
        if spec.taints_context:
            self._mark_tainted()
        task_id = self.task_manager.start(name, clean)
        self.audit.record("tool_start", tool=name, task_id=task_id)
        return Admission(task_id=task_id, args=clean, decision=decision)

    def finish(self, task_id: str, result: Any, error: Exception | None = None) -> None:
        if error is not None:
            changed = self.task_manager.finish(task_id, status="failed", error=str(error))
            status = "failed"
            detail = str(error)
        else:
            status = "failed" if is_failure(result) else "completed"
            detail = str(result) if status == "failed" else ""
            changed = self.task_manager.finish(task_id, status=status, error=detail)
        record = self.task_manager.get(task_id)
        self.audit.record(
            "tool_finish",
            task_id=task_id,
            tool=record.tool_name if record else "?",
            status=status if changed else (record.status if record else "?"),
            ignored=not changed,
            error=detail,
        )

    def cancel_running(self, reason: str = "Acil durdurma") -> int:
        self.broker.cancel_all()
        book = getattr(self.policy, "grants", None)
        if book is not None:
            revoked = book.revoke_all(reason)
            if revoked:
                self.audit.record("grants_revoked", count=revoked, reason=reason)
        return self.task_manager.cancel_running(reason)


def _describe(name: str, args: dict[str, Any], reason: str) -> str:
    lines = [reason + "."]
    for key, value in list(args.items())[:6]:
        text = str(value)
        lines.append(f"{key}: {text[:160]}{'…' if len(text) > 160 else ''}")
    return "\n".join(lines)
