"""P2-1: changing an existing WhatsApp contact's number needs explicit approval."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions import whatsapp
from core.policy import PolicyEngine
from core.tool_registry import ToolSpec

STORE: dict = {}


def fake_update(patch_dict):
    for key, value in patch_dict.get("whatsapp_contacts", {}).items():
        STORE[key] = value


def spec():
    return ToolSpec("save_whatsapp_contact", "", {}, risk_level="write")


class ContactBase(unittest.TestCase):
    def setUp(self):
        STORE.clear()
        for target, replacement in (
            (whatsapp, ("_load_contacts", lambda: dict(STORE))),
            (whatsapp, ("update_memory", fake_update)),
        ):
            p = patch.object(target, replacement[0], replacement[1])
            p.start()
            self.addCleanup(p.stop)
        self.policy = PolicyEngine()

    def decide(self, name, phone, tainted=False):
        args = {"display_name": name, "phone_number": phone}
        return self.policy.evaluate(spec(), args, tainted=tainted)


class ChangeKindTests(ContactBase):
    def test_unknown_name_is_new(self):
        self.assertEqual(whatsapp.contact_change_kind("Ali", "5551112233"), "new")

    def test_same_number_is_same_even_with_other_formatting(self):
        whatsapp.save_whatsapp_contact("Ali", "5551112233")
        self.assertEqual(
            whatsapp.contact_change_kind("ali", "+90 555 111 22 33"), "same"
        )

    def test_different_number_is_a_change(self):
        whatsapp.save_whatsapp_contact("Ali", "5551112233")
        self.assertEqual(whatsapp.contact_change_kind("Ali", "5559998877"), "change")

    def test_unparseable_stored_number_counts_as_change(self):
        STORE["ali"] = {"value": "???", "display_name": "Ali"}
        self.assertEqual(whatsapp.contact_change_kind("Ali", "5551112233"), "change")

    def test_invalid_new_number_is_not_reported_as_a_change(self):
        whatsapp.save_whatsapp_contact("Ali", "5551112233")
        self.assertEqual(whatsapp.contact_change_kind("Ali", "12"), "same")


class SaveMessageTests(ContactBase):
    def test_new_and_update_are_worded_differently(self):
        first = whatsapp.save_whatsapp_contact("Ali", "5551112233")
        self.assertIn("kaydedildi", first)
        second = whatsapp.save_whatsapp_contact("Ali", "5559998877")
        self.assertIn("güncellendi", second)
        self.assertEqual(STORE["ali"]["value"], "+905559998877")


class PolicyTests(ContactBase):
    def test_new_contact_needs_no_approval(self):
        self.assertEqual(self.decide("Ali", "5551112233").action, "allow")

    def test_unchanged_resave_needs_no_approval(self):
        whatsapp.save_whatsapp_contact("Ali", "5551112233")
        self.assertEqual(self.decide("Ali", "5551112233").action, "allow")

    def test_number_change_asks_with_a_clear_reason(self):
        whatsapp.save_whatsapp_contact("Ali", "5551112233")
        d = self.decide("Ali", "5559998877")
        self.assertEqual(d.action, "confirm")
        self.assertIn("numarası", d.reason)

    def test_lookup_failure_fails_closed(self):
        whatsapp.save_whatsapp_contact("Ali", "5551112233")
        with patch.object(whatsapp, "contact_change_kind", side_effect=OSError):
            self.assertEqual(self.decide("Ali", "5559998877").action, "confirm")

    def test_tainted_new_contact_still_asks(self):
        self.assertEqual(
            self.decide("Ali", "5551112233", tainted=True).action, "confirm"
        )


if __name__ == "__main__":
    unittest.main()
