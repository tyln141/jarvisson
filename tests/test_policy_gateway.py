import asyncio
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core import features
from core.approvals import ApprovalBroker
from core.audit import AuditLog
from core.policy import PolicyEngine
from core.redaction import redact
from core.task_manager import TaskManager
from core.tool_gateway import ToolGateway, ToolGatewayError
from core.tool_registry import ToolRegistry, ToolRegistryError, ToolSpec


def _declarations():
    text = {"type": "STRING"}
    return [
        {"name": "sys_info", "description": "", "parameters": {"type": "OBJECT", "properties": {"query": text}}},
        {"name": "open_app", "description": "", "parameters": {"type": "OBJECT", "properties": {"app_name": text}, "required": ["app_name"]}},
        {"name": "analyze_screen", "description": "", "parameters": {"type": "OBJECT", "properties": {"query": text}}},
        {"name": "delete_calendar_event", "description": "", "parameters": {"type": "OBJECT", "properties": {"title": text}}},
        {"name": "shell_run", "description": "", "parameters": {"type": "OBJECT", "properties": {"command": text}}},
        {"name": "brand_new_tool", "description": "", "parameters": {"type": "OBJECT", "properties": {}}},
        {
            "name": "send_whatsapp_message",
            "description": "",
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "message": text,
                    "send_now": {"type": "BOOLEAN"},
                    "limit": {"type": "NUMBER"},
                },
                "required": ["message"],
            },
        },
    ]


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry.from_declarations(_declarations())

    def test_risk_table_is_fail_closed(self):
        self.assertEqual(self.registry.get("sys_info").risk_level, "read")
        self.assertEqual(self.registry.get("open_app").risk_level, "write")
        self.assertEqual(self.registry.get("brand_new_tool").risk_level, "write")

    def test_only_untrusted_content_tools_taint(self):
        self.assertTrue(self.registry.get("analyze_screen").taints_context)
        self.assertFalse(self.registry.get("sys_info").taints_context)

    def test_coerce_normalizes_strings_and_drops_unknown_keys(self):
        clean = self.registry.coerce_args(
            "send_whatsapp_message",
            {"message": "x", "send_now": "false", "limit": "5", "evil": "1"},
        )
        self.assertIs(clean["send_now"], False)
        self.assertEqual(clean["limit"], 5)
        self.assertNotIn("evil", clean)

    def test_overlong_string_is_rejected(self):
        with self.assertRaises(ToolRegistryError):
            self.registry.validate("open_app", {"app_name": "a" * 9000})


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry.from_declarations(_declarations())
        self.policy = PolicyEngine()

    def decide(self, name, args=None, **kwargs):
        return self.policy.evaluate(self.registry.get(name), args or {}, **kwargs).action

    def test_read_and_plain_write_are_allowed(self):
        self.assertEqual(self.decide("sys_info"), "allow")
        self.assertEqual(self.decide("open_app", {"app_name": "Spotify"}), "allow")

    def test_external_send_and_delete_need_confirmation(self):
        self.assertEqual(self.decide("send_whatsapp_message", {"message": "x", "send_now": True}), "confirm")
        self.assertEqual(self.decide("send_whatsapp_message", {"message": "x", "send_now": False}), "allow")
        self.assertEqual(self.decide("delete_calendar_event", {"title": "t"}), "confirm")

    def test_tainted_context_escalates_write_but_not_read(self):
        self.assertEqual(self.decide("open_app", {"app_name": "x"}, tainted=True), "confirm")
        self.assertEqual(self.decide("sys_info", tainted=True), "allow")

    def test_rollback_flag_disables_policy_but_not_critical(self):
        relaxed = PolicyEngine(enforce=False)
        spec = self.registry.get("delete_calendar_event")
        self.assertEqual(relaxed.evaluate(spec, {}).action, "allow")
        critical = ToolSpec("x", "", {}, risk_level="critical")
        self.assertEqual(relaxed.evaluate(critical, {}).action, "confirm")

    def test_unknown_risk_string_is_treated_as_write(self):
        weird = ToolSpec("x", "", {}, risk_level="banana")
        self.assertEqual(self.policy.evaluate(weird, {}, tainted=True).action, "confirm")


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def make_gateway(self, requester=None, timeout=1.0, audit=None):
        registry = ToolRegistry.from_declarations(_declarations())
        gateway = ToolGateway(
            registry,
            TaskManager(),
            threading.Event(),
            policy=PolicyEngine(),
            broker=ApprovalBroker(requester, timeout_s=timeout),
            audit=audit or AuditLog(enabled=False),
        )
        return gateway

    async def test_confirm_without_requester_fails_closed(self):
        gateway = self.make_gateway(requester=None)
        with self.assertRaises(ToolGatewayError):
            await gateway.admit("send_whatsapp_message", {"message": "x", "send_now": True})
        self.assertEqual(gateway.task_manager.snapshot(), [])

    async def test_approved_call_is_admitted_with_normalized_args(self):
        async def approve(_req):
            return True

        gateway = self.make_gateway(approve)
        admission = await gateway.admit(
            "send_whatsapp_message", {"message": "x", "send_now": "true", "junk": 1}
        )
        self.assertEqual(admission.args, {"message": "x", "send_now": True})
        self.assertEqual(admission.decision.action, "confirm")
        self.assertEqual(gateway.task_manager.snapshot()[0]["status"], "running")

    async def test_denied_and_timed_out_approvals_run_nothing(self):
        async def deny(_req):
            return False

        async def hang(_req):
            await asyncio.sleep(5)
            return True

        for requester, timeout in ((deny, 1.0), (hang, 0.05)):
            gateway = self.make_gateway(requester, timeout=timeout)
            with self.assertRaises(ToolGatewayError):
                await gateway.admit("delete_calendar_event", {"title": "t"})
            self.assertEqual(gateway.task_manager.snapshot(), [])

    async def test_taint_requires_approval_until_next_user_turn(self):
        gateway = self.make_gateway(requester=None)  # any confirm => deny
        await gateway.admit("analyze_screen", {"query": "q"})  # read, allowed, taints
        with self.assertRaises(ToolGatewayError):
            await gateway.admit("open_app", {"app_name": "Spotify"})
        gateway.new_user_turn()
        await gateway.admit("open_app", {"app_name": "Spotify"})

    async def test_validation_errors_are_gateway_errors(self):
        gateway = self.make_gateway()
        with self.assertRaises(ToolGatewayError):
            await gateway.admit("open_app", {})
        with self.assertRaises(ToolGatewayError):
            await gateway.admit("no_such_tool", {})

    async def test_shutdown_blocks_admission(self):
        gateway = self.make_gateway()
        gateway.shutdown_event.set()
        with self.assertRaises(ToolGatewayError):
            await gateway.admit("sys_info", {})

    async def test_emergency_stop_denies_pending_approval(self):
        started = asyncio.Event()

        async def wait_forever(_req):
            started.set()
            await asyncio.sleep(30)
            return True

        gateway = self.make_gateway(wait_forever, timeout=30)
        pending = asyncio.ensure_future(
            gateway.admit("delete_calendar_event", {"title": "t"})
        )
        await asyncio.wait_for(started.wait(), 2)
        gateway.cancel_running("Emergency Stop")
        with self.assertRaises(ToolGatewayError):
            await asyncio.wait_for(pending, 2)

    async def test_caller_cancellation_is_not_swallowed_by_broker(self):
        started = asyncio.Event()

        async def wait_forever(_req):
            started.set()
            await asyncio.sleep(30)
            return True

        gateway = self.make_gateway(wait_forever, timeout=30)
        pending = asyncio.ensure_future(
            gateway.admit("delete_calendar_event", {"title": "t"})
        )
        await asyncio.wait_for(started.wait(), 2)
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending

    async def test_audit_records_policy_approval_and_finish(self):
        async def approve(_req):
            return True

        with tempfile.TemporaryDirectory() as directory:
            gateway = self.make_gateway(approve, audit=AuditLog(Path(directory)))
            admission = await gateway.admit("delete_calendar_event", {"title": "t"})
            gateway.finish(admission.task_id, "tamam")
            lines = [
                json.loads(line)
                for path in Path(directory).glob("*.jsonl")
                for line in path.read_text(encoding="utf-8").splitlines()
            ]
        events = [entry["event"] for entry in lines]
        self.assertEqual(events, ["policy", "approval", "tool_start", "tool_finish"])
        self.assertTrue(lines[1]["approved"])


class TaskManagerTests(unittest.TestCase):
    def test_cancelled_task_cannot_become_completed(self):
        tasks = TaskManager()
        task_id = tasks.start("demo", {})
        self.assertEqual(tasks.cancel_running("Emergency Stop"), 1)
        self.assertFalse(tasks.finish(task_id, status="completed"))
        self.assertEqual(tasks.get(task_id).status, "cancelled")

    def test_cancel_sets_event_and_runs_hooks_once(self):
        tasks = TaskManager()
        task_id = tasks.start("demo", {})
        calls = []
        tasks.add_cancel_hook(task_id, lambda: calls.append("kill"))
        event = tasks.cancel_event(task_id)
        self.assertFalse(event.is_set())
        tasks.cancel(task_id)
        tasks.cancel(task_id)
        self.assertTrue(event.is_set())
        self.assertEqual(calls, ["kill"])

    def test_failing_hook_does_not_block_cancel(self):
        tasks = TaskManager()
        task_id = tasks.start("demo", {})

        def boom():
            raise RuntimeError("x")

        tasks.add_cancel_hook(task_id, boom)
        self.assertTrue(tasks.cancel(task_id))
        self.assertEqual(tasks.get(task_id).status, "cancelled")

    def test_pruning_never_drops_running_tasks(self):
        tasks = TaskManager(max_records=20)
        first = tasks.start("long", {})
        for _ in range(60):
            tasks.finish(tasks.start("quick", {}))
        self.assertEqual(tasks.get(first).status, "running")

    def test_nested_secrets_are_redacted(self):
        tasks = TaskManager()
        tasks.start("demo", {"opts": {"api_key": "SECRET", "list": [{"token": "T"}]}})
        dumped = json.dumps(tasks.snapshot())
        self.assertNotIn("SECRET", dumped)
        self.assertNotIn('"T"', dumped)


class AuditAndFeatureTests(unittest.TestCase):
    def test_redact_masks_keys_and_key_shaped_values(self):
        out = redact({"password": "p", "note": "key AIza" + "a" * 30, "n": {"Authorization": "x"}})
        self.assertEqual(out["password"], "[REDACTED]")
        self.assertNotIn("AIza", out["note"])
        self.assertEqual(out["n"]["Authorization"], "[REDACTED]")

    def test_audit_never_raises_when_unwritable(self):
        audit = AuditLog(Path("Z:/definitely/not/writable"))
        with patch("pathlib.Path.mkdir", side_effect=OSError("denied")):
            audit.record("x", a=1)  # must not raise

    def test_disabled_audit_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            AuditLog(Path(directory), enabled=False).record("x")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_feature_flag_precedence(self):
        self.assertTrue(features.is_enabled("policy_enforce", config_reader=lambda: {}))
        self.assertFalse(features.is_enabled("policy_enforce", config_reader=lambda: {"policy_enforce": False}))
        with patch.dict(os.environ, {"JARVIS_FEATURE_POLICY_ENFORCE": "1"}):
            self.assertTrue(features.is_enabled("policy_enforce", config_reader=lambda: {"policy_enforce": False}))
        with patch.dict(os.environ, {"JARVIS_FEATURE_POLICY_ENFORCE": "0"}):
            self.assertFalse(features.is_enabled("policy_enforce", config_reader=lambda: {}))


if __name__ == "__main__":
    unittest.main()
