"""HUD V2.1 phase B: data pages and the Emergency Stop control, in a real Tk window.

No real Gemini/mic/network.  Same harness as test_single_window.
"""

import json
import sys
import time
import tkinter as tk
import unittest
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud import nav, page_data, theme
from tests.test_single_window import SingleWindowBase, pump


def toplevels(root):
    return [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]


def all_buttons(widget):
    found = []
    for child in widget.winfo_children():
        if isinstance(child, tk.Button):
            found.append(child)
        found.extend(all_buttons(child))
    return found


class PagesBase(SingleWindowBase):
    def setUp(self):
        super().setUp()
        self.stop = MagicMock()
        self.center = self.make_center(on_stop=self.stop)
        self.ui.control_center = self.center
        pump(self.ui.root, 0.3)

    def open(self, key):
        self.center.nav_buttons[key].invoke()
        pump(self.ui.root, 0.1)
        return self.center.page_manager.data_pages[key]

    @staticmethod
    def press(page, label):
        for child in page.controls.winfo_children():
            if isinstance(child, tk.Button) and str(child.cget("text")) == label:
                child.invoke()
                return
        raise AssertionError(f"no button {label!r}")

    def ids(self, page, section):
        return list(page.trees[section].get_children())


class PageRenderTests(PagesBase):
    def test_every_built_data_page_renders_without_error(self):
        for key in page_data.PAGE_DATA:
            with self.subTest(page=key):
                page = self.open(key)
                self.assertTrue(page.winfo_ismapped())
                self.assertTrue(str(page.title.cget("text")))

    def test_only_settings_is_still_a_placeholder(self):
        pending = [i.key for i in nav.NAV_ITEMS if not i.implemented]
        self.assertEqual(pending, ["settings"])
        for item in nav.NAV_ITEMS:
            text = str(self.center.nav_buttons[item.key].cget("text"))
            self.assertEqual("yakında" in text, item.key == "settings")

    def test_unchanged_data_does_not_rebuild_the_tables(self):
        page = self.open("tools")
        tree = page.trees["tools"]
        self.center.page_manager.refresh("tools", force=True)
        self.assertIs(page.trees["tools"], tree)

    def test_broken_data_source_shows_unavailable_instead_of_crashing(self):
        def broken(_vm):
            raise RuntimeError("x")

        with patch.dict(page_data.PAGE_DATA, {"tools": broken}):
            self.center.page_manager.refresh("tools", force=True)
        notes = self.center.page_manager.data_pages["tools"].notes
        self.assertIn("Unavailable", str(notes.cget("text")))

    def test_tools_page_lists_every_registered_tool(self):
        page = self.open("tools")
        self.assertEqual(
            sorted(self.ids(page, "tools")), sorted(self.runtime.registry.names())
        )

    def test_agents_page_has_lanes_and_no_fake_agents(self):
        page = self.open("agents")
        self.assertEqual(set(self.ids(page, "lanes")), set(self.runtime.jobs.limits))
        self.assertEqual(self.ids(page, "agents"), [])
        self.assertIn("Not configured", str(page.empty_labels["agents"].cget("text")))

    def test_ai_core_never_offers_unimplemented_providers_as_available(self):
        page = self.open("ai_core")
        tree = page.trees["providers"]
        states = {i: tree.item(i, "values")[1] for i in tree.get_children()}
        self.assertEqual(states["gemini"], "Implemented")
        self.assertEqual(
            {v for k, v in states.items() if k != "gemini"}, {"Not implemented"}
        )

    def test_approval_banner_and_bottom_bar_stay_on_data_pages(self):
        self.ui.approval_meta = {"r1": ("Onay gerekli: dev_patch", "detay")}
        for key in ("tasks", "activity_logs", "memory"):
            self.open(key)
            self.center.refresh_approvals()
            pump(self.ui.root, 0.05)
            self.assertTrue(self.center.approval_banner.winfo_ismapped(), key)
            self.assertTrue(self.center.entry.winfo_ismapped(), key)


class TaskPageTests(PagesBase):
    def seed(self):
        store = self.runtime.store
        job = store.create("x", "uzun görev", {}, 5, "default")
        store.set_status(job, "running")
        return job

    def test_running_job_appears_and_buttons_use_the_view_model(self):
        job = self.seed()
        page = self.open("tasks")
        self.assertIn(job, self.ids(page, "running"))
        page.trees["running"].selection_set(job)
        with patch.object(self.center.vm, "pause", return_value=True) as pause:
            self.press(page, "Duraklat / Devam")
        pause.assert_called_once_with(job)
        with patch.object(self.center.vm, "cancel", return_value=True) as cancel:
            self.press(page, "İptal")
        cancel.assert_called_once_with(job)

    def test_selecting_a_job_shows_its_detail(self):
        job = self.seed()
        page = self.open("tasks")
        page.trees["running"].selection_set(job)
        pump(self.ui.root, 0.1)
        detail = cast(tk.Label, self.center.page_manager._detail)
        self.assertIn("uzun görev", str(detail.cget("text")))

    def test_buttons_do_nothing_without_a_selection(self):
        page = self.open("tasks")
        with patch.object(self.center.vm, "cancel") as cancel:
            self.press(page, "İptal")
        cancel.assert_not_called()


class LogsPageTests(PagesBase):
    def test_filter_controls_narrow_the_audit_rows(self):
        directory = Path(self.directory.name) / "audit"
        directory.mkdir()
        entries = [
            {
                "ts": 1,
                "event": "policy",
                "tool": "a",
                "risk": "read",
                "action": "allow",
            },
            {
                "ts": 2,
                "event": "approval",
                "tool": "b",
                "approved": False,
                "outcome": "timeout",
            },
        ]
        day = time.strftime("%Y-%m-%d")
        (directory / f"audit-{day}.jsonl").write_text(
            "\n".join(json.dumps(e) for e in entries), encoding="utf-8"
        )
        self.center.vm.audit_dir = lambda: directory  # type: ignore[method-assign]
        page = self.open("activity_logs")
        self.assertEqual(len(self.ids(page, "logs")), 2)
        self.center.page_manager.log_vars["event"].set("approval")
        self.press(page, "Filtrele")
        pump(self.ui.root, 0.1)
        rows = [page.trees["logs"].item(i, "values") for i in self.ids(page, "logs")]
        self.assertEqual(len(rows), 1)
        self.assertIn("timeout", rows[0][5])


class MemoryPageTests(PagesBase):
    def test_delete_asks_first_and_declining_keeps_the_record(self):
        scope = self.runtime.active_scope()
        self.runtime.memory.put(scope, "k1", "bir değer")
        page = self.open("memory")
        ids = self.ids(page, "items") or self.ids(page, "pending")
        self.assertTrue(ids)
        section = "items" if self.ids(page, "items") else "pending"
        page.trees[section].selection_set(ids[0])
        with patch("hud.pages.messagebox.askyesno", return_value=False) as ask:
            self.press(page, "Sil")
        ask.assert_called_once()
        self.assertTrue(self.runtime.memory.list(scope, 10))


class EmergencyStopTests(PagesBase):
    def test_one_click_runs_the_stop_immediately_without_any_dialog(self):
        before = len(toplevels(self.ui.root))
        with (
            patch("hud.control_center.messagebox") as box,
            patch("hud.pages.messagebox") as box2,
        ):
            started = time.monotonic()
            self.center.stop_button.invoke()
            elapsed = time.monotonic() - started
        self.stop.assert_called_once()
        self.assertLess(elapsed, 0.5)  # no armed/2 s delay
        for m in (box, box2):
            self.assertEqual(m.mock_calls, [])
        pump(self.ui.root, 0.1)
        self.assertEqual(len(toplevels(self.ui.root)), before)

    def test_f12_stops_with_a_single_key_press(self):
        self.center.win.focus_force()
        pump(self.ui.root, 0.1)
        self.center.win.event_generate("<F12>")
        pump(self.ui.root, 0.2)
        self.stop.assert_called_once()

    def test_stop_works_on_every_page(self):
        for key in ("tasks", "tools", "settings", "command_center"):
            self.center.show_page(key)
            self.center.stop_button.invoke()
        self.assertEqual(self.stop.call_count, 4)

    def test_a_failing_stop_callback_does_not_raise_into_tk(self):
        self.stop.side_effect = RuntimeError("boom")
        self.center.stop_button.invoke()
        self.assertIn("Acil durdurma hatası", str(self.center.status.cget("text")))

    def test_stop_without_a_callback_is_a_noop(self):
        center = self.make_center()
        center.stop_button.invoke()

    def test_the_button_is_red_big_far_right_and_set_apart(self):
        pump(self.ui.root, 0.3)
        stop = self.center.stop_button
        self.assertEqual(str(stop.cget("bg")).lower(), theme.DANGER.lower())
        others = [b for b in all_buttons(self.center.entry.master) if b is not stop]
        self.assertTrue(others)
        # no other bottom-bar control is red-filled
        for b in others:
            self.assertNotEqual(str(b.cget("bg")).lower(), theme.DANGER.lower())
        # far right of the bar
        self.assertGreater(stop.winfo_rootx(), max(b.winfo_rootx() for b in others))
        # bigger than any neighbour
        self.assertGreater(
            stop.winfo_reqwidth(), max(b.winfo_reqwidth() for b in others)
        )
        self.assertGreater(
            stop.winfo_reqheight(), max(b.winfo_reqheight() for b in others)
        )
        # a clear gap to the nearest control
        nearest_right_edge = max(b.winfo_rootx() + b.winfo_width() for b in others)
        self.assertGreaterEqual(stop.winfo_rootx() - nearest_right_edge, 30)
        self.assertEqual(str(stop.cget("text")).count("ACİL DURDUR"), 1)


if __name__ == "__main__":
    unittest.main()
