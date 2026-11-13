"""Phase 7 / L2: mission grants — scoped, expiring, revocable; never above `write`, never when tainted."""

import asyncio
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.approvals import ApprovalBroker
from core.audit import AuditLog
from core.grants import Grant, GrantBook, GrantError
from core.policy import PolicyEngine
from core.task_manager import TaskManager
from core.tool_gateway import ToolGateway, ToolGatewayError
from core.tool_registry import ToolRegistry, ToolSpec

SPECS = {
    "file_copy": ToolSpec("file_copy", "", {}, "write"),
    "file_mkdir": ToolSpec("file_mkdir", "", {}, "write"),
    "open_app": ToolSpec("open_app", "", {}, "write"),
    "sys_info": ToolSpec("sys_info", "", {}, "read"),
    "dev_patch": ToolSpec("dev_patch", "", {}, "high"),
    "youtube_publish": ToolSpec("youtube_publish", "", {}, "critical"),
    "delete_calendar_event": ToolSpec("delete_calendar_event", "", {}, "write"),
    "send_whatsapp_message": ToolSpec("send_whatsapp_message", "", {}, "write"),
}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.budget_ok = True
        self.book = GrantBook(clock=self.clock, budget_ok=lambda: self.budget_ok)
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self._tmp.cleanup)
        self.root = str(Path(self._tmp.name).resolve())

    def issue(self, tools=("file_copy",), **kw):
        return self.book.issue("m1", list(tools), SPECS.get, **kw)

    def policy(self, level="L2", strict=True):
        return PolicyEngine(autonomy=level, strict_writes=strict, grants=self.book)


class IssueTests(Base):
    def test_issue_returns_an_active_scoped_grant(self):
        grant = self.issue(("file_copy", "file_mkdir"), minutes=10, max_calls=5)
        self.assertEqual(grant.tools, frozenset({"file_copy", "file_mkdir"}))
        self.assertEqual(grant.expires_at, 1000.0 + 600)
        self.assertEqual(self.book.active(), [grant])

    def test_only_write_tools_can_be_granted(self):
        for tool in ("sys_info", "dev_patch", "youtube_publish"):
            with self.assertRaises(GrantError, msg=tool):
                self.issue((tool,))

    def test_external_effect_and_destructive_tools_can_never_be_granted(self):
        for tool in ("delete_calendar_event", "send_whatsapp_message"):
            with self.assertRaises(GrantError, msg=tool):
                self.issue((tool,))

    def test_unknown_tools_and_bad_limits_are_refused(self):
        with self.assertRaises(GrantError):
            self.issue(("yok_arac",))
        with self.assertRaises(GrantError):
            self.issue(())
        with self.assertRaises(GrantError):
            self.issue(max_calls=0)
        with self.assertRaises(GrantError):
            self.issue(max_calls=1000)
        with self.assertRaises(GrantError):
            self.issue(minutes=0)
        with self.assertRaises(GrantError):
            self.issue(minutes=24 * 60)


class AuthorizeTests(Base):
    def spec(self, name="file_copy"):
        return SPECS[name]

    def test_authorize_consumes_calls_until_the_limit(self):
        self.issue(max_calls=2)
        self.assertIsNotNone(self.book.authorize(self.spec(), {}))
        self.assertIsNotNone(self.book.authorize(self.spec(), {}))
        self.assertIsNone(self.book.authorize(self.spec(), {}))

    def test_peek_does_not_consume(self):
        grant = self.issue(max_calls=1)
        self.assertIsNotNone(self.book.authorize(self.spec(), {}, consume=False))
        self.assertEqual(grant.used, 0)

    def test_tool_outside_the_grant_is_not_covered(self):
        self.issue(("file_copy",))
        self.assertIsNone(self.book.authorize(self.spec("open_app"), {}))

    def test_expiry(self):
        self.issue(minutes=5)
        self.clock.now += 301
        self.assertIsNone(self.book.authorize(self.spec(), {}))
        self.assertEqual(self.book.active(), [])

    def test_tainted_context_suspends_grants_without_consuming(self):
        grant = self.issue()
        self.assertIsNone(self.book.authorize(self.spec(), {}, tainted=True))
        self.assertEqual(grant.used, 0)
        self.assertIsNotNone(self.book.authorize(self.spec(), {}, tainted=False))

    def test_budget_pressure_suspends_grants(self):
        self.issue()
        self.budget_ok = False
        self.assertIsNone(self.book.authorize(self.spec(), {}))
        self.budget_ok = True
        self.assertIsNotNone(self.book.authorize(self.spec(), {}))

    def test_roots_limit_path_arguments(self):
        self.issue(roots=[self.root])
        inside = str(Path(self.root) / "a.txt")
        self.assertIsNotNone(self.book.authorize(self.spec(), {"src": inside, "dst": inside + ".bak"}))
        self.assertIsNone(self.book.authorize(self.spec(), {"src": inside, "dst": "C:/Windows/x.txt"}))
        self.assertIsNone(self.book.authorize(self.spec(), {"src": self.root + "/../outside.txt"}))

    def test_relative_paths_resolve_inside_the_first_root(self):
        self.issue(roots=[self.root])
        self.assertIsNotNone(self.book.authorize(self.spec(), {"src": "klasor/a.txt"}))
        self.assertIsNone(self.book.authorize(self.spec(), {"src": "../kacis.txt"}))

    def test_revoke_variants(self):
        a = self.book.issue("m1", ["file_copy"], SPECS.get)
        b = self.book.issue("m2", ["file_copy"], SPECS.get)
        self.assertTrue(self.book.revoke(a.id, "kullanıcı"))
        self.assertEqual(self.book.active(), [b])
        self.assertEqual(self.book.revoke_mission("m2"), 1)
        self.assertEqual(self.book.active(), [])
        self.assertFalse(self.book.revoke("yok"))
        self.book.issue("m3", ["file_copy"], SPECS.get)
        self.assertEqual(self.book.revoke_all("acil durdurma"), 1)
        self.assertIsNone(self.book.authorize(self.spec(), {}))

    def test_describe_mentions_tools_limits_and_expiry(self):
        text = self.book.describe(self.issue(("file_copy",), minutes=15, max_calls=7, roots=[self.root]))
        for needle in ("file_copy", "7", "15", Path(self.root).name):
            self.assertIn(needle, text)


class PolicyMatrixTests(Base):
    def decide(self, policy, name, args=None, **kw):
        return policy.evaluate(SPECS[name], args or {}, **kw)

    def test_default_policy_behaviour_is_unchanged(self):
        policy = PolicyEngine()
        self.assertEqual(self.decide(policy, "file_copy").action, "allow")
        self.assertEqual(self.decide(policy, "file_copy", tainted=True).action, "confirm")
        self.assertEqual(self.decide(policy, "dev_patch").action, "confirm")
        self.assertEqual(self.decide(policy, "youtube_publish").action, "confirm")
        self.assertEqual(self.decide(policy, "sys_info").action, "allow")

    def test_strict_l1_asks_for_every_write(self):
        policy = self.policy("L1")
        self.assertEqual(self.decide(policy, "file_copy").action, "confirm")
        self.assertEqual(self.decide(policy, "sys_info").action, "allow")

    def test_l1_ignores_grants(self):
        self.issue()
        self.assertEqual(self.decide(self.policy("L1"), "file_copy").action, "confirm")

    def test_l2_with_a_grant_allows_covered_writes_and_marks_the_grant(self):
        grant = self.issue()
        decision = self.decide(self.policy("L2"), "file_copy")
        self.assertEqual(decision.action, "allow")
        self.assertEqual(decision.grant_id, grant.id)
        self.assertEqual(grant.used, 1)

    def test_l2_without_a_covering_grant_still_asks(self):
        self.issue(("file_mkdir",))
        self.assertEqual(self.decide(self.policy("L2"), "file_copy").action, "confirm")

    def test_grants_never_lift_high_critical_or_external_effects(self):
        self.issue()
        policy = self.policy("L2")
        self.assertEqual(self.decide(policy, "dev_patch").action, "confirm")
        self.assertEqual(self.decide(policy, "youtube_publish").action, "confirm")
        self.assertEqual(self.decide(policy, "delete_calendar_event").action, "confirm")
        self.assertEqual(self.decide(policy, "send_whatsapp_message", {"send_now": True}).action, "confirm")

    def test_taint_wins_over_a_grant(self):
        grant = self.issue()
        self.assertEqual(self.decide(self.policy("L2"), "file_copy", tainted=True).action, "confirm")
        self.assertEqual(grant.used, 0)

    def test_forecast_does_not_consume(self):
        grant = self.issue(max_calls=1)
        policy = self.policy("L2")
        self.assertEqual(self.decide(policy, "file_copy", consume=False).action, "allow")
        self.assertEqual(grant.used, 0)
        self.assertEqual(self.decide(policy, "file_copy").action, "allow")
        self.assertEqual(self.decide(policy, "file_copy").action, "confirm")

    def test_l0_advisor_denies_everything_but_reads(self):
        policy = self.policy("L0", strict=False)
        self.assertEqual(self.decide(policy, "sys_info").action, "allow")
        for name in ("file_copy", "dev_patch", "youtube_publish"):
            self.assertEqual(self.decide(policy, name).action, "deny", name)

    def test_unknown_autonomy_falls_back_to_l1(self):
        policy = PolicyEngine(autonomy="L9", strict_writes=True, grants=self.book)
        self.assertEqual(policy.autonomy, "L1")


class GatewayTests(Base):
    def make(self, level="L2"):
        registry = ToolRegistry.from_declarations([
            {"name": "file_copy", "description": "", "parameters": {"type": "OBJECT", "properties": {}}}])
        self.records = []
        audit = AuditLog(enabled=False)
        audit.record = lambda event, **kw: self.records.append((event, kw))  # type: ignore[method-assign]
        self.asked = []

        async def requester(request):
            self.asked.append(request.tool)
            return False

        gateway = ToolGateway(registry, TaskManager(), threading.Event(), policy=self.policy(level),
                              broker=ApprovalBroker(requester), audit=audit)
        return gateway

    def test_granted_call_runs_without_asking_and_is_audited(self):
        grant = self.issue()
        gateway = self.make()
        asyncio.run(gateway.admit("file_copy", {}))
        self.assertEqual(self.asked, [])
        used = [kw for event, kw in self.records if event == "grant_used"]
        self.assertEqual(used[0]["grant_id"], grant.id)

    def test_taint_in_the_gateway_suspends_the_grant(self):
        self.issue()
        gateway = self.make()
        gateway._mark_tainted()
        with self.assertRaises(ToolGatewayError):
            asyncio.run(gateway.admit("file_copy", {}))
        self.assertEqual(self.asked, ["file_copy"])

    def test_emergency_stop_revokes_every_grant(self):
        self.issue()
        gateway = self.make()
        gateway.cancel_running("Acil durdurma")
        self.assertEqual(self.book.active(), [])
        with self.assertRaises(ToolGatewayError):
            asyncio.run(gateway.admit("file_copy", {}))
        self.assertEqual(self.asked, ["file_copy"])

    def test_exhausted_grant_falls_back_to_asking(self):
        self.issue(max_calls=1)
        gateway = self.make()
        asyncio.run(gateway.admit("file_copy", {}))
        with self.assertRaises(ToolGatewayError):
            asyncio.run(gateway.admit("file_copy", {}))
        self.assertEqual(self.asked, ["file_copy"])


class HudGrantTests(Base):
    def vm(self, level="L2", strict=True, steps=("file_copy", "dev_patch", "sys_info", "file_mkdir")):
        from types import SimpleNamespace
        from unittest.mock import patch

        from core import grants as grants_mod
        from core import policy as policy_mod
        from hud.viewmodel import HudViewModel

        registry = SimpleNamespace(get=lambda name: SPECS.get(name))
        runtime = SimpleNamespace(registry=registry, state={})
        vm = HudViewModel.__new__(HudViewModel)
        vm.runtime = runtime
        vm.workspace = SimpleNamespace(roots=lambda: [Path(self.root)])
        vm.task_detail = lambda job_id: {"steps": [{"tool": t} for t in steps]} if job_id == "j1" else None  # type: ignore[method-assign]
        for p in (patch.object(grants_mod, "shared", lambda: self.book),
                  patch.object(policy_mod, "default_policy", lambda: PolicyEngine(autonomy=level, strict_writes=strict))):
            p.start()
            self.addCleanup(p.stop)
        return vm

    def test_candidates_are_only_the_write_tools_in_the_plan(self):
        self.assertEqual(self.vm().grant_candidates("j1"), ["file_copy", "file_mkdir"])
        self.assertEqual(self.vm().grant_candidates("yok"), [])

    def test_issue_requires_l2_and_strict_writes(self):
        for level, strict in (("L1", True), ("L2", False)):
            result = self.vm(level, strict).grant_issue("j1")
            self.assertFalse(result["ok"])
            self.assertIn("L2", result["message"])
        self.assertEqual(self.book.active(), [])

    def test_issue_scopes_the_grant_to_the_plan_and_the_workspace(self):
        result = self.vm().grant_issue("j1", minutes=10, max_calls=5)
        self.assertTrue(result["ok"], result)
        grant = self.book.active()[0]
        self.assertEqual(grant.tools, frozenset({"file_copy", "file_mkdir"}))
        self.assertEqual(grant.mission_id, "j1")
        self.assertEqual(grant.roots, (self.root,))

    def test_issue_without_write_tools_or_workspace_is_refused(self):
        self.assertFalse(self.vm(steps=("sys_info", "dev_patch")).grant_issue("j1")["ok"])
        vm = self.vm()
        vm.workspace = None
        self.assertFalse(vm.grant_issue("j1")["ok"])

    def test_list_and_revoke(self):
        vm = self.vm()
        gid = vm.grant_issue("j1")["grant_id"]
        self.assertIn("file_copy", vm.grants()[0]["text"])
        self.assertTrue(vm.grant_revoke(gid))
        self.assertEqual(vm.grants(), [])

    def test_mission_finish_revokes_its_grants(self):
        from core.events import EventBus
        from core.grants import revoke_on_finish
        bus = EventBus()
        revoke_on_finish(bus, self.book)
        self.issue()
        bus.publish("job.finished", job_id="m1", status="completed")
        self.assertEqual(self.book.active(), [])


class DataclassTests(unittest.TestCase):
    def test_grant_is_inactive_after_revocation(self):
        grant = Grant("g", "m", frozenset({"x"}), (), 3, 10.0, created=0.0)
        grant.state = "revoked"
        self.assertFalse(grant.is_active(5.0))


if __name__ == "__main__":
    unittest.main()
