"""P1-6: the audit log says WHY an approval did not happen, without leaking data."""

import asyncio
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.approvals import ApprovalBroker, ApprovalRequest
from core.policy import PolicyEngine
from core.task_manager import TaskManager
from core.tool_gateway import ToolGateway, ToolGatewayError
from core.tool_registry import ToolRegistry

SECRET = "AIza" + "Sy" + "FAKE" * 8  # synthetic marker, not a real key


class SpyAudit:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def record(self, event, **fields):
        self.events.append((event, fields))

    def of(self, name):
        return [f for e, f in self.events if e == name]


def request():
    return ApprovalRequest("t", "high", "Onay", "detay")


class BrokerReasonTests(unittest.IsolatedAsyncioTestCase):
    async def reason_of(self, broker):
        req = request()
        approved = await broker.request(req)
        return approved, broker.pop_reason(req.request_id)

    async def test_approved(self):
        async def yes(_r):
            return True

        self.assertEqual(await self.reason_of(ApprovalBroker(yes)), (True, "approved"))

    async def test_user_denied(self):
        async def no(_r):
            return False

        self.assertEqual(await self.reason_of(ApprovalBroker(no)), (False, "denied"))

    async def test_timeout(self):
        async def hang(_r):
            await asyncio.sleep(5)
            return True

        broker = ApprovalBroker(hang, timeout_s=0.05)
        self.assertEqual(await self.reason_of(broker), (False, "timeout"))

    async def test_no_requester(self):
        self.assertEqual(
            await self.reason_of(ApprovalBroker(None)), (False, "no_requester")
        )

    async def test_requester_error_reports_type_only(self):
        async def boom(_r):
            raise ValueError(SECRET)

        approved, reason = await self.reason_of(ApprovalBroker(boom))
        self.assertFalse(approved)
        self.assertEqual(reason, "requester_error:ValueError")
        self.assertNotIn(SECRET, reason)

    async def test_cancelled_by_emergency_stop(self):
        started = asyncio.Event()

        async def wait(_r):
            started.set()
            await asyncio.sleep(5)
            return True

        broker = ApprovalBroker(wait, timeout_s=5)
        req = request()
        task = asyncio.ensure_future(broker.request(req))
        await started.wait()
        broker.cancel_all()
        self.assertFalse(await task)
        self.assertEqual(broker.pop_reason(req.request_id), "cancelled")

    async def test_reason_is_consumed_once_and_unknown_is_empty(self):
        async def yes(_r):
            return True

        broker = ApprovalBroker(yes)
        req = request()
        await broker.request(req)
        self.assertEqual(broker.pop_reason(req.request_id), "approved")
        self.assertEqual(broker.pop_reason(req.request_id), "")


class GatewayAuditTests(unittest.IsolatedAsyncioTestCase):
    def gateway(self, requester, timeout=1.0):
        decl = [
            {
                "name": "send_whatsapp_message",
                "description": "",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "message": {"type": "STRING"},
                        "send_now": {"type": "BOOLEAN"},
                    },
                    "required": ["message"],
                },
            }
        ]
        audit = SpyAudit()
        gw = ToolGateway(
            ToolRegistry.from_declarations(decl),
            TaskManager(),
            threading.Event(),
            policy=PolicyEngine(),
            broker=ApprovalBroker(requester, timeout_s=timeout),
            audit=audit,  # type: ignore[arg-type]
        )
        return gw, audit

    async def admit(self, gw):
        with self.assertRaises(ToolGatewayError):
            await gw.admit("send_whatsapp_message", {"message": "x", "send_now": True})

    async def test_denial_reason_is_in_the_approval_audit_record(self):
        async def no(_r):
            return False

        gw, audit = self.gateway(no)
        await self.admit(gw)
        record = audit.of("approval")[0]
        self.assertIs(record["approved"], False)
        self.assertEqual(record["outcome"], "denied")

    async def test_timeout_reason_is_audited(self):
        async def hang(_r):
            await asyncio.sleep(5)

        gw, audit = self.gateway(hang, timeout=0.05)
        await self.admit(gw)
        self.assertEqual(audit.of("approval")[0]["outcome"], "timeout")

    async def test_requester_failure_audits_type_but_no_message(self):
        async def boom(_r):
            raise RuntimeError(SECRET)

        gw, audit = self.gateway(boom)
        await self.admit(gw)
        record = audit.of("approval")[0]
        self.assertEqual(record["outcome"], "requester_error:RuntimeError")
        self.assertNotIn(SECRET, repr(audit.events))

    async def test_approved_call_is_audited_as_approved(self):
        async def yes(_r):
            return True

        gw, audit = self.gateway(yes)
        await gw.admit("send_whatsapp_message", {"message": "x", "send_now": True})
        self.assertEqual(audit.of("approval")[0]["outcome"], "approved")


if __name__ == "__main__":
    unittest.main()
