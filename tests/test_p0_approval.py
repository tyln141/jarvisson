"""P0-1: approval UX. Spoken consent stays invalid; only the HUD click approves.

No real Gemini, microphone or desktop control. Tk is real (skipped when unavailable).
"""

import asyncio
import sys
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.approvals import ApprovalBroker
from core.tool_gateway import ToolGatewayError
from core.tool_registry import ToolRegistry, ToolSpec
from hud.viewmodel import HudViewModel
from tests.test_single_window import SingleWindowBase, pump

ROOT = Path(__file__).resolve().parent.parent
PROMPT = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")


def _labels(widget) -> str:
    texts = []
    for child in widget.winfo_children():
        if isinstance(child, (tk.Label, tk.Button)):
            texts.append(str(child.cget("text")))
        texts.append(_labels(child))
    return "\n".join(texts)


class ModelFacingGuidanceTests(unittest.TestCase):
    def test_prompt_tells_the_model_to_ask_for_the_hud_button_not_a_spoken_yes(self):
        self.assertIn("ONAYLA", PROMPT)
        self.assertRegex(
            PROMPT, r"(?i)sesli (evet|onay)[^\n]{0,80}(geçerli değil|sayılmaz|yetki)"
        )

    def test_denial_message_explains_the_hud_requirement(self):
        from core.agent_core import AgentCore
        import threading

        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                "risky", "", {"type": "OBJECT", "properties": {}}, risk_level="high"
            )
        )

        async def deny(_request):
            return False

        core = AgentCore(registry, threading.Event(), approval_requester=deny)
        with self.assertRaises(ToolGatewayError) as ctx:
            asyncio.run(core.admit_tool("risky", {}))
        text = str(ctx.exception)
        self.assertIn(
            "onaylamadı", text.lower()
        )  # keeps the denial classification markers
        self.assertIn("ONAYLA", text)
        self.assertIn("sesli", text.lower())

    def test_default_approval_timeout_gives_a_speaking_user_time_to_click(self):
        self.assertGreaterEqual(ApprovalBroker().timeout_s, 120)

    def test_no_voice_channel_exists_on_the_broker(self):
        broker = ApprovalBroker()
        self.assertFalse(
            asyncio.run(
                broker.request(
                    SimpleNamespace(  # type: ignore[arg-type]
                        tool="x", risk="high", title="t", detail="d", request_id="r1"
                    )
                )
            )
        )  # no requester -> deny


class ViewModelApprovalTests(unittest.TestCase):
    def test_pending_items_expose_request_ids_and_resolve_calls_the_ui(self):
        calls = []
        ui = SimpleNamespace(
            approval_meta={"r1": ("Onay gerekli: desktop_act", "detay")},
            resolve_approval=lambda rid, ok: calls.append((rid, ok)) or True,
        )
        vm = HudViewModel(SimpleNamespace(), ui)
        self.assertEqual(
            vm.pending_approval_items(),
            [{"id": "r1", "title": "Onay gerekli: desktop_act", "detail": "detay"}],
        )
        self.assertTrue(vm.resolve_approval("r1", True))
        self.assertEqual(calls, [("r1", True)])

    def test_resolve_without_ui_support_is_false(self):
        vm = HudViewModel(SimpleNamespace(), SimpleNamespace(approval_meta={}))
        self.assertFalse(vm.resolve_approval("r1", True))


class ApprovalUiTests(SingleWindowBase):
    def setUp(self):
        super().setUp()
        self.center = self.make_center()
        self.ui.control_center = self.center
        self.answers: list[bool] = []

    def ask(
        self,
        request_id="r1",
        title="Onay gerekli: desktop_act",
        detail="dry_run: False",
    ):
        # main.py passes the broker timeout so the dialog can show a countdown
        self.ui.request_approval(
            request_id, title, detail, self.answers.append, timeout_s=120
        )
        pump(self.ui.root, 0.3)

    def test_dialog_states_that_spoken_yes_is_invalid_and_shows_a_countdown(self):
        self.ask()
        dialog = next(
            w
            for w in self.ui.root.winfo_children()
            if isinstance(w, tk.Toplevel) and w is not self.center.win
        )
        text = _labels(dialog)
        self.assertIn("ONAYLA", text)
        self.assertRegex(text.lower(), r"sesli.*(geçerli değil|sayılmaz)")
        self.assertRegex(text, r"\d+ sn")

    def test_pending_approval_is_always_visible_in_the_control_center_banner(self):
        self.assertFalse(self.center.approval_banner.winfo_ismapped())
        self.ask()
        self.assertTrue(self.center.approval_banner.winfo_ismapped())
        self.assertIn("desktop_act", _labels(self.center.approval_banner))

    def test_banner_buttons_resolve_through_the_same_callback(self):
        self.ask()
        self.center.approval_allow_btn.invoke()
        pump(self.ui.root, 0.2)
        self.assertEqual(self.answers, [True])
        self.assertFalse(self.center.approval_banner.winfo_ismapped())
        self.ask("r2")
        self.center.approval_deny_btn.invoke()
        pump(self.ui.root, 0.2)
        self.assertEqual(self.answers, [True, False])

    def test_unknown_request_id_never_approves(self):
        self.assertFalse(self.ui.resolve_approval("nope", True))
        self.assertEqual(self.answers, [])

    def test_minimized_control_center_is_brought_forward_for_an_approval(self):
        self.center.win.iconify()
        pump(self.ui.root, 0.2)
        self.ask()
        self.assertEqual(self.center.win.state(), "normal")

    def test_dialog_closing_clears_the_banner(self):
        self.ask()
        self.ui.dismiss_approval("r1")
        pump(self.ui.root, 0.3)
        self.assertFalse(self.center.approval_banner.winfo_ismapped())
        self.assertEqual(self.answers, [False])


if __name__ == "__main__":
    unittest.main()
