"""HUD V2.1 phases D/E: notification tray, Ctrl+K search, themes, layout."""

import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud import nav, notifications, overlays, search, settings_model, theme
from tests.test_hud_pages_tk import PagesBase, toplevels
from tests.test_single_window import pump


def luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    ]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class ThemeTests(unittest.TestCase):
    def test_both_palettes_are_readable(self):
        for name, p in (("dark", theme.DARK), ("light", theme.LIGHT)):
            with self.subTest(palette=name):
                self.assertGreaterEqual(contrast(p["TEXT"], p["BG"]), 7)
                self.assertGreaterEqual(contrast(p["TEXT"], p["PANEL"]), 7)
                self.assertGreaterEqual(contrast(p["MUTED"], p["BG"]), 4.5)
                self.assertGreaterEqual(contrast(p["ON_DANGER"], p["DANGER"]), 4.5)
                self.assertGreaterEqual(contrast(p["ON_WARNING"], p["WARNING"]), 4.5)
        self.assertEqual(set(theme.LIGHT), set(theme.DARK))

    def test_mode_selection_and_safe_fallback(self):
        with patch.dict("os.environ", {"JARVIS_HUD_THEME": "light"}):
            self.assertEqual(theme.configured_mode(), "light")
        with patch.dict("os.environ", {"JARVIS_HUD_THEME": "x", "APPDATA": "Z:/none"}):
            self.assertEqual(theme.configured_mode(), "dark")

    def test_theme_is_a_restart_setting_saved_in_config(self):
        field = settings_model.BY_KEY["hud_theme"]
        self.assertEqual(field.status, settings_model.RESTART)
        self.assertEqual(field.choices, ("dark", "light"))


class NotificationModelTests(unittest.TestCase):
    ROWS = [
        {"ts": 5, "event": "approval", "tool": "a", "approved": True},
        {"ts": 4, "event": "approval", "tool": "b", "approved": False,
         "outcome": "timeout"},
        {"ts": 3, "event": "tool_finish", "tool": "c", "status": "failed"},
        {"ts": 2, "event": "tool_finish", "tool": "d", "status": "completed"},
        {"ts": 1, "event": "policy", "tool": "e", "action": "deny", "reason": "r"},
        {"ts": 0, "event": "tool_start", "tool": "f"},
    ]

    def test_only_meaningful_events_become_notes(self):
        notes = notifications.from_audit(self.ROWS)
        self.assertEqual(
            [n.level for n in notes], ["ok", "warn", "error", "warn"]
        )
        self.assertIn("timeout", notes[1].detail)

    def test_tray_dedupes_tracks_unread_and_clears(self):
        tray = notifications.Tray()
        notes = notifications.from_audit(self.ROWS)
        tray.absorb(notes)
        tray.absorb(notes)
        self.assertEqual(len(tray.items()), 4)
        self.assertEqual(tray.unread(), 4)
        self.assertEqual(tray.worst_unread(), "error")
        tray.mark_read()
        self.assertEqual(tray.unread(), 0)
        tray.add("warn", "yeni", ts=99)
        self.assertEqual(tray.unread(), 1)
        tray.clear()
        self.assertEqual(tray.items(), [])

    def test_tray_is_bounded(self):
        tray = notifications.Tray(limit=3)
        for i in range(10):
            tray.add("info", str(i), ts=i + 1)
        self.assertEqual([n.title for n in tray.items()], ["9", "8", "7"])


class SearchModelTests(unittest.TestCase):
    def setUp(self):
        self.index = search.build_index(["file_read", "dev_patch"])

    def test_pages_settings_and_tools_are_found(self):
        self.assertEqual(search.search(self.index, "memory")[0].target, "memory")
        hit = search.search(self.index, "gemini api")[0]
        self.assertEqual((hit.kind, hit.target), ("setting", "ai_api"))
        self.assertEqual(search.search(self.index, "dev_patch")[0].kind, "tool")

    def test_turkish_folding_and_empty_query(self):
        self.assertEqual(search.search(self.index, "ŞEHİR")[0].extra, "location.city")
        self.assertEqual(search.search(self.index, "  "), [])
        self.assertTrue(search.search(self.index, "KONUM"))  # Location › Konum fields

    def test_every_page_is_indexed(self):
        pages = {h.target for h in self.index if h.kind == "page"}
        self.assertEqual(pages, {i.key for i in nav.NAV_ITEMS})


class InteractionTests(PagesBase):
    def test_bell_counts_unread_and_tray_lists_them(self):
        self.center.notify("warn", "deneme")
        self.assertIn("1", str(self.center.bell_button.cget("text")))
        self.center.open_tray()
        pump(self.ui.root, 0.1)
        window = self.center._tray_window
        self.assertIn("deneme", " ".join(window.box.get(0, "end")))
        self.assertEqual(str(self.center.bell_button.cget("text")), "🔔")
        window.close()

    def test_emergency_stop_raises_a_notification_and_a_failure_one(self):
        self.center.stop_button.invoke()
        self.assertTrue(
            any("Acil durdurma" in n.title for n in self.center.tray.items())
        )
        self.stop.side_effect = RuntimeError("x")
        self.center.stop_button.invoke()
        self.assertTrue(
            any(n.level == "error" for n in self.center.tray.items())
        )

    def test_new_pending_approval_notifies_once_and_detail_opens(self):
        self.ui.approval_meta = {"r1": ("Onay gerekli: dev_patch", "ayrıntı metni")}
        self.ui._approval_callbacks = {"r1": lambda _v: None}
        for _ in range(3):
            self.center.refresh_approvals()
        titles = [n.title for n in self.center.tray.items()]
        self.assertEqual(sum("Onay bekleniyor" in t for t in titles), 1)
        before = len(toplevels(self.center.win))
        self.center.approval_detail_btn.invoke()
        pump(self.ui.root, 0.1)
        self.assertEqual(len(toplevels(self.center.win)), before + 1)

    def test_palette_opens_with_ctrl_k_and_navigates(self):
        self.center.win.focus_force()
        pump(self.ui.root, 0.1)
        self.center.win.event_generate("<Control-k>")
        pump(self.ui.root, 0.2)
        palette = self.center._palette
        self.assertTrue(palette.win.winfo_exists())
        palette.var.set("tools")
        palette.pick()
        pump(self.ui.root, 0.1)
        self.assertEqual(self.center.current_page, "tools")

    def test_a_settings_hit_opens_that_section(self):
        hit = search.search(search.build_index([]), "ses modu")[0]
        self.center._go(hit)
        self.assertEqual(self.center.current_page, "settings")
        self.assertEqual(self.center.settings_page.section, "voice")

    def test_top_bar_has_search_bell_and_gear(self):
        self.center.gear_button.invoke()
        self.assertEqual(self.center.current_page, "settings")
        self.assertIn("Ctrl+K", str(self.center.search_button.cget("text")))

    def test_side_panels_can_be_hidden_from_settings(self):
        values = {"hud_show_left_panel": False, "hud_show_right_panel": True}
        getter = lambda k, d=None: values.get(k, d)  # noqa: E731
        with patch("app_config.get_app_config_value", getter):
            self.center.apply_layout()
        self.assertFalse(self.center._left_panel.winfo_manager())
        self.assertTrue(self.center._right_panel.winfo_manager())
        self.center.apply_layout()
        self.assertTrue(self.center._left_panel.winfo_manager())

    def test_saving_settings_applies_layout_and_notifies(self):
        self.center._settings_saved(["voice"])
        self.assertTrue(
            any("Ayarlar kaydedildi" in n.title for n in self.center.tray.items())
        )

    def test_overlays_are_not_extra_main_windows_after_close(self):
        palette = overlays.Palette(self.center.win, [], lambda _h: None)
        palette.win.destroy()
        self.assertFalse(
            [w for w in toplevels(self.center.win) if isinstance(w, tk.Toplevel)]
        )


if __name__ == "__main__":
    unittest.main()
