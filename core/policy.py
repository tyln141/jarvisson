"""Central permission policy: risk level + arguments + taint -> decision.

Rules (first match wins):
1. ``critical``  -> always confirm (never disabled by the rollback flag).
2. policy disabled (rollback flag) -> allow.
3. ``high``      -> confirm.
4. externally visible / destructive calls (WhatsApp send, delete_*) -> confirm.
5. ``write`` while the context is *tainted* (untrusted screen/web content was
   read since the last user turn) -> confirm.
6. unknown risk string -> treated as ``write`` (fail-closed).
7. otherwise allow.

Confirmation is a HUD action only.  A spoken "yes" is deliberately not an
approval channel because spoken text can be injected through untrusted audio.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .tool_registry import ToolSpec

RISK_ORDER = {"read": 0, "write": 1, "high": 2, "critical": 3}


@dataclass(frozen=True)
class Decision:
    action: str  # "allow" | "confirm" | "deny"
    reason: str
    risk: str


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "evet"}
    return bool(value)


def external_effect_reason(name: str, args: dict[str, Any]) -> str:
    """Return a human reason when the call leaves the machine or destroys data."""
    if name == "send_whatsapp_message" and _truthy(args.get("send_now")):
        return "WhatsApp mesajı otomatik gönderilecek"
    if name.startswith("delete_"):
        return "Kalıcı silme işlemi"
    return ""


class PolicyEngine:
    def __init__(self, *, enforce: bool = True) -> None:
        self.enforce = enforce

    def evaluate(self, spec: ToolSpec, args: dict[str, Any], *, tainted: bool = False) -> Decision:
        risk = spec.risk_level if spec.risk_level in RISK_ORDER else "write"
        if risk == "critical":
            return Decision("confirm", "Kritik işlem", risk)
        if not self.enforce:
            return Decision("allow", "Politika kapalı (policy_enforce=0)", risk)
        if risk == "high":
            return Decision("confirm", "Yüksek riskli işlem", risk)
        reason = external_effect_reason(spec.name, args)
        if reason:
            return Decision("confirm", reason, risk)
        if risk == "write" and tainted:
            return Decision(
                "confirm",
                "Güvenilmeyen içerik (ekran/web) okunduktan sonra yazma işlemi",
                risk,
            )
        return Decision("allow", "İzin verildi", risk)
