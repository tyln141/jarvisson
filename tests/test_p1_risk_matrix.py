"""P1-3: risk class per operation type for shell/browser/app/WhatsApp tools.

Reviewed, not loosened: these tests pin the current (conservative) matrix so a
later edit cannot silently relax it.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.policy import PolicyEngine
from core.tool_registry import ToolRegistry, ToolRegistryError


def registry() -> ToolRegistry:
    import main

    return ToolRegistry.from_declarations(main.TOOL_DECLARATIONS)


class RiskMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = registry()
        cls.policy = PolicyEngine()

    def decide(self, name, args, tainted=False):
        clean = self.reg.coerce_args(name, args)
        self.reg.validate(name, clean)
        return self.policy.evaluate(self.reg.get(name), clean, tainted=tainted)

    def test_side_effecting_tools_are_at_least_write(self):
        for name in (
            "shell_run",
            "browser_control",
            "open_app",
            "send_whatsapp_message",
            "save_whatsapp_contact",
        ):
            with self.subTest(name=name):
                self.assertEqual(self.reg.get(name).risk_level, "write")

    def test_plain_operations_are_allowed_when_context_is_trusted(self):
        cases = {
            "shell_run": {"command": "hostname"},
            "browser_control": {"action": "open_url", "url": "example.com"},
            "open_app": {"app_name": "notepad"},
            "send_whatsapp_message": {"message": "selam", "phone_number": "5551234567"},
            "save_whatsapp_contact": {
                "display_name": "Ali",
                "phone_number": "5551234567",
            },
        }
        for name, args in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.decide(name, args).action, "allow")

    def test_every_one_asks_after_untrusted_content_was_read(self):
        cases = {
            "shell_run": {"command": "nslookup example.com"},
            "browser_control": {"action": "search", "query": "x"},
            "open_app": {"app_name": "notepad"},
            "send_whatsapp_message": {"message": "m", "phone_number": "5551234567"},
            "save_whatsapp_contact": {
                "display_name": "Ali",
                "phone_number": "5551234567",
            },
        }
        for name, args in cases.items():
            with self.subTest(name=name):
                self.assertEqual(
                    self.decide(name, args, tainted=True).action, "confirm"
                )

    def test_whatsapp_draft_vs_automatic_send(self):
        base = {"message": "selam", "phone_number": "5551234567"}
        self.assertEqual(self.decide("send_whatsapp_message", base).action, "allow")
        self.assertEqual(
            self.decide("send_whatsapp_message", {**base, "send_now": False}).action,
            "allow",
        )
        sent = self.decide("send_whatsapp_message", {**base, "send_now": True})
        self.assertEqual(sent.action, "confirm")
        self.assertIn("gönderil", sent.reason)

    def test_send_now_string_forms_are_normalised_before_policy(self):
        base = {"message": "selam", "phone_number": "5551234567"}
        self.assertEqual(
            self.decide("send_whatsapp_message", {**base, "send_now": "evet"}).action,
            "confirm",
        )
        self.assertEqual(
            self.decide("send_whatsapp_message", {**base, "send_now": "false"}).action,
            "allow",
        )

    def test_ambiguous_send_now_is_rejected_not_guessed(self):
        with self.assertRaises(ToolRegistryError):
            self.decide(
                "send_whatsapp_message",
                {"message": "m", "phone_number": "5551234567", "send_now": "belki"},
            )

    def test_advisor_mode_denies_all_of_them(self):
        advisor = PolicyEngine(autonomy="L0")
        for name in (
            "shell_run",
            "browser_control",
            "open_app",
            "send_whatsapp_message",
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    advisor.evaluate(self.reg.get(name), {}).action, "deny"
                )


class ShellAllowlistTests(unittest.TestCase):
    """shell_run stays write (not read) only because the allowlist is tight."""

    def test_allowlist_is_read_only_diagnostics(self):
        from actions import shell

        self.assertEqual(
            shell.SAFE_EXECUTABLES,
            {
                "getmac",
                "hostname",
                "ipconfig",
                "netstat",
                "nslookup",
                "ping",
                "systeminfo",
                "tasklist",
                "tracert",
                "where",
                "whoami",
            },
        )

    def test_chaining_and_shells_are_refused(self):
        from actions import shell

        for command in (
            "hostname & del x",
            "powershell -c 1",
            "cmd /c dir",
            "C:\\x\\ping.exe",
        ):
            with self.subTest(command=command):
                self.assertIn("Güvenlik", shell.shell_run(command))


if __name__ == "__main__":
    unittest.main()
