"""Central permission policy: risk level + arguments + taint -> decision.

Autonomy: L0 advisor (reads only, everything else denied), L1 supervised (default), L2 mission
grants (``strict_writes`` + a user-issued grant pre-approves covered ``write`` calls).

Rules (first match wins):
0. L0 advisor     -> deny anything above ``read``.
1. ``critical``  -> always confirm (never disabled by the rollback flag).
2. policy disabled (rollback flag) -> allow.
2b. desktop dry-run preview (``desktop_act``/``desktop_launch_app`` unless
   ``dry_run`` is literally False) -> allow as ``read``; no input is sent.
3. ``high``      -> confirm.
4. externally visible / destructive calls (WhatsApp send, delete_*) -> confirm.
5. ``write`` while the context is *tainted* (untrusted screen/web content was
   read since the last user turn) -> confirm.
6. unknown risk string -> treated as ``write`` (fail-closed).
6b. ``strict_writes`` (opt-in, plan-faithful L1): ``write`` -> confirm unless an L2 grant covers it.
7. otherwise allow.

Confirmation is a HUD action only.  A spoken "yes" is deliberately not an
approval channel because spoken text can be injected through untrusted audio.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from .tool_registry import ToolSpec

RISK_ORDER = {"read": 0, "write": 1, "high": 2, "critical": 3}


@dataclass(frozen=True)
class Decision:
    action: str  # "allow" | "confirm" | "deny"
    reason: str
    risk: str
    grant_id: str = ""


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "evet"}
    return bool(value)


DESKTOP_INPUT_TOOLS = frozenset({"desktop_act", "desktop_launch_app"})


def is_desktop_preview(name: str, args: dict[str, Any]) -> bool:
    """True when a desktop input tool runs as a harmless dry-run preview.

    Mirrors the handlers exactly (``args.get("dry_run", True) is not False``):
    only a literal ``False`` makes the call real, so any doubt stays a preview
    on the handler side and the policy can never be looser than the handler.
    """
    return name in DESKTOP_INPUT_TOOLS and args.get("dry_run", True) is not False


def external_effect_reason(name: str, args: dict[str, Any]) -> str:
    """Return a human reason when the call leaves the machine or destroys data."""
    if name == "send_whatsapp_message" and _truthy(args.get("send_now")):
        return "WhatsApp mesajı otomatik gönderilecek"
    if name.startswith("delete_"):
        return "Kalıcı silme işlemi"
    if name == "save_whatsapp_contact" and _contact_number_changes(args):
        return "Kayıtlı bir kişinin telefon numarası değiştirilecek"
    if name == "workspace_add" and _is_broad_folder(str(args.get("path", ""))):
        return "Geniş kapsamlı klasör (kullanıcı klasörü veya üstü) bağlanacak"
    return ""


def _contact_number_changes(args: dict[str, Any]) -> bool:
    """True when saving would replace an existing contact's number (fail-closed)."""
    try:
        from actions.whatsapp import contact_change_kind

        kind = contact_change_kind(
            str(args.get("display_name", "")), str(args.get("phone_number", ""))
        )
    except Exception:
        return True  # cannot tell: ask
    return kind == "change"


def _is_broad_folder(path: str) -> bool:
    """True for the user's home folder or any of its parents (e.g. C:\\Users).

    Ordinary project folders are low risk (Workspace.add_root already refuses
    drive roots, system and AppData folders); a workspace this wide would
    expose the whole profile.
    """
    if not path.strip():
        return False
    try:
        expanded = os.path.expandvars(os.path.expanduser(path.strip()))
        resolved = os.path.normcase(os.path.realpath(expanded))
        home = os.path.normcase(os.path.realpath(os.path.expanduser("~")))
        return home == resolved or home.startswith(resolved.rstrip("\\/") + os.sep)
    except (OSError, ValueError):
        return True  # unreadable path: ask


AUTONOMY_LEVELS = ("L0", "L1", "L2")


class PolicyEngine:
    def __init__(self, *, enforce: bool = True, autonomy: str = "L1", strict_writes: bool = False,
                 grants: Any = None) -> None:
        self.enforce = enforce
        self.autonomy = autonomy if autonomy in AUTONOMY_LEVELS else "L1"
        self.strict_writes = strict_writes
        self.grants = grants  # GrantBook | None

    def evaluate(self, spec: ToolSpec, args: dict[str, Any], *, tainted: bool = False,
                 consume: bool = True) -> Decision:
        risk = spec.risk_level if spec.risk_level in RISK_ORDER else "write"
        if self.autonomy == "L0" and risk != "read":
            return Decision("deny", "Danışman modu (L0): araç çalıştırılmaz", risk)
        if risk == "critical":
            return Decision("confirm", "Kritik işlem", risk)
        if not self.enforce:
            return Decision("allow", "Politika kapalı (policy_enforce=0)", risk)
        if is_desktop_preview(spec.name, args):
            # dry-run uses a no-input backend: nothing is launched or sent.
            return Decision("allow", "Masaüstü önizlemesi (dry_run): girdi gönderilmez", "read")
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
        if risk == "write" and self.strict_writes:
            grant = None
            if self.autonomy == "L2" and self.grants is not None:
                grant = self.grants.authorize(spec, args, tainted=tainted, consume=consume)
            if grant is not None:
                return Decision("allow", f"Görev paketi izni ({grant.id})", risk, grant.id)
            return Decision("confirm", "Yazma işlemi onayı (gözetimli mod)", risk)
        return Decision("allow", "İzin verildi", risk)


def default_policy() -> PolicyEngine:
    """Production policy from feature flags / app config (the single construction point)."""
    from . import features, grants
    autonomy = "L1"
    try:
        from app_config import get_app_config_value
        autonomy = str(get_app_config_value("autonomy") or "L1").upper()
    except Exception:
        pass
    return PolicyEngine(enforce=features.is_enabled("policy_enforce"), autonomy=autonomy,
                        strict_writes=features.is_enabled("strict_writes"), grants=grants.shared())
