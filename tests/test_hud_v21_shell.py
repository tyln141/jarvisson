"""HUD V2.1 phase A shell: navigation inside ONE window, honest placeholders,
the approval banner and bottom bar stay reachable on every page.

No real Gemini/mic/network; Tk only (same harness as test_single_window).
"""

import sys
import tkinter as tk
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud import nav, theme
from tests.test_single_window import SingleWindowBase, pump


def _toplevels(root):
    return [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]


class ShellTests(SingleWindowBase):
    def setUp(self):
        super().setUp()
        self.center = self.make_center()
        self.ui.control_center = self.center
        pump(self.ui.root, 0.3)

    def mapped_pages(self):
        return [k for k, p in self.center.pages.items() if p.winfo_ismapped()]

    def test_command_center_is_the_default_page(self):
        self.assertEqual(self.center.current_page, "command_center")
        self.assertEqual(self.mapped_pages(), ["command_center"])

    def test_every_menu_has_a_button_and_a_page(self):
        self.assertEqual(list(self.center.nav_buttons), [i.key for i in nav.NAV_ITEMS])
        self.assertEqual(set(self.center.pages), {i.key for i in nav.NAV_ITEMS})

    def test_switching_pages_never_opens_a_window(self):
        before = len(_toplevels(self.ui.root))
        for item in nav.NAV_ITEMS:
            self.center.nav_buttons[item.key].invoke()
            pump(self.ui.root, 0.05)
            self.assertEqual(self.mapped_pages(), [item.key])
        self.assertEqual(len(_toplevels(self.ui.root)), before)

    def test_settings_marks_missing_backends_not_implemented_with_no_fake_data(self):
        self.center.show_page("settings")
        self.center.settings_page.show_section("voice")
        texts = []

        def walk(w):
            if isinstance(w, tk.Label):
                texts.append(str(w.cget("text")))
            for c in w.winfo_children():
                walk(c)

        walk(self.center.pages["settings"])
        joined = " ".join(texts)
        self.assertIn("Not implemented", joined)
        self.assertNotRegex(joined, r"\d+\s*(Running|Active)")

    def test_unbuilt_menu_entries_are_marked_in_the_nav(self):
        # Every page exists now; the "yakında" marker only applies to unbuilt ones.
        for item in nav.NAV_ITEMS:
            text = str(self.center.nav_buttons[item.key].cget("text"))
            self.assertEqual("yakında" in text, not item.implemented)
        self.assertTrue(all(i.implemented for i in nav.NAV_ITEMS))

    def test_selected_menu_is_highlighted(self):
        self.center.show_page("tools")
        self.assertEqual(
            str(self.center.nav_buttons["tools"].cget("bg")).lower(),
            theme.PRIMARY.lower(),
        )
        self.assertNotEqual(
            str(self.center.nav_buttons["memory"].cget("bg")).lower(),
            theme.PRIMARY.lower(),
        )

    def test_unknown_page_key_is_ignored(self):
        self.center.show_page("nope")
        self.assertEqual(self.center.current_page, "command_center")

    def test_approval_banner_is_visible_on_every_page(self):
        self.ui.approval_meta = {"r1": ("Onay gerekli: desktop_act", "detay")}
        self.ui._approval_callbacks = {"r1": lambda _v: None}
        for key in ("settings", "tools", "command_center"):
            self.center.show_page(key)
            self.center.refresh_approvals()
            pump(self.ui.root, 0.1)
            self.assertTrue(self.center.approval_banner.winfo_ismapped(), key)

    def test_bottom_bar_stays_on_every_page(self):
        for key in ("memory", "routines"):
            self.center.show_page(key)
            pump(self.ui.root, 0.05)
            self.assertTrue(self.center.entry.winfo_ismapped(), key)

    def test_health_label_is_derived_and_never_a_fake_green_optimal(self):
        self.center._refresh_health()
        text = str(self.center.health_label.cget("text"))
        self.assertNotIn("optimal", text.lower())
        self.assertTrue(text.startswith("●"))
        # nothing in a test environment is fully verified (tools registry, mic)
        self.assertNotEqual(
            str(self.center.health_label.cget("fg")).lower(), theme.SUCCESS.lower()
        )

    def test_theme_tokens_are_what_the_window_uses(self):
        self.assertEqual(str(self.center.win.cget("bg")).lower(), theme.BG.lower())


if __name__ == "__main__":
    unittest.main()
