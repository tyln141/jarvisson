"""HUD V2.1 phase A: theme tokens, navigation model, component-level status.

Pure logic, no Tk.  The status rules encode the brief's "no fake green" rule.
"""

import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud import components, nav, theme


class ThemeTests(unittest.TestCase):
    def test_brief_palette_is_exact(self):
        self.assertEqual(theme.DARK["BG"], "#080E19")
        self.assertEqual(theme.DARK["SECONDARY"], "#101B2B")
        self.assertEqual(theme.DARK["PANEL"], "#15243A")
        self.assertEqual(theme.DARK["PRIMARY"], "#1677FF")
        self.assertEqual(theme.DARK["ELECTRIC"], "#36B9FF")
        self.assertEqual(theme.DARK["TURQUOISE"], "#36D6D0")
        self.assertEqual(theme.DARK["SUCCESS"], "#35C98A")
        self.assertEqual(theme.DARK["WARNING"], "#F0B84B")
        self.assertEqual(theme.DARK["DANGER"], "#F06470")
        self.assertEqual(theme.DARK["TEXT"], "#E7EFFB")

    def test_every_token_is_a_hex_colour(self):
        for name in theme.TOKENS:
            with self.subTest(name=name):
                self.assertRegex(getattr(theme, name), r"^#[0-9A-Fa-f]{6}$")

    def test_level_colours_follow_the_status_semantics(self):
        self.assertEqual(theme.LEVEL_COLOR["ok"], theme.SUCCESS)
        self.assertEqual(theme.LEVEL_COLOR["warn"], theme.WARNING)
        self.assertEqual(theme.LEVEL_COLOR["error"], theme.DANGER)
        # unknown / not verified is muted, never green
        self.assertEqual(theme.LEVEL_COLOR["unknown"], theme.MUTED)
        self.assertNotEqual(theme.LEVEL_COLOR["unknown"], theme.SUCCESS)


class NavTests(unittest.TestCase):
    def test_eleven_menus_in_brief_order(self):
        self.assertEqual(
            [i.key for i in nav.NAV_ITEMS],
            [
                "command_center",
                "ai_core",
                "agents",
                "tasks",
                "tools",
                "workspace",
                "knowledge_base",
                "memory",
                "routines",
                "activity_logs",
                "settings",
            ],
        )

    def test_keys_unique_and_titles_present(self):
        keys = [i.key for i in nav.NAV_ITEMS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(i.title.strip() for i in nav.NAV_ITEMS))

    def test_only_built_pages_are_marked_implemented(self):
        built = {i.key for i in nav.NAV_ITEMS if i.implemented}
        self.assertEqual(built, nav.IMPLEMENTED_PAGES)
        self.assertIn("command_center", built)

    def test_default_page_is_command_center(self):
        self.assertEqual(nav.DEFAULT_PAGE, "command_center")
        self.assertIsNotNone(nav.item("command_center"))
        self.assertIsNone(nav.item("nope"))


def signals(**kw):
    base: dict[str, Any] = dict(
        ui_state="LISTENING",
        api_key_present=True,
        muted=False,
        paused=False,
        workspace_roots=1,
        routines_enabled=True,
        tools_count=99,
        tools_errors=0,
        storage_writable=True,
        storage_free_gb=50.0,
    )
    base.update(kw)
    return components.Signals(**base)  # type: ignore[arg-type]


def by_key(items):
    return {c.key: c for c in items}


class ComponentTests(unittest.TestCase):
    def build(self, **kw):
        return by_key(components.build_components(signals(**kw)))

    def test_seven_components_in_brief_order(self):
        keys = [c.key for c in components.build_components(signals())]
        self.assertEqual(
            keys,
            [
                "runtime",
                "provider",
                "voice",
                "workspace",
                "scheduler",
                "tools",
                "storage",
            ],
        )

    def test_provider_connected_only_with_a_live_session_state(self):
        for state in ("LISTENING", "SPEAKING", "THINKING"):
            self.assertEqual(self.build(ui_state=state)["provider"].state, "Connected")
        self.assertEqual(self.build(ui_state="ERROR")["provider"].level, "error")
        self.assertEqual(
            self.build(ui_state="INITIALISING")["provider"].state, "Connecting"
        )

    def test_a_saved_key_alone_is_not_a_connection(self):
        provider = self.build(ui_state=None)["provider"]
        self.assertNotEqual(provider.state, "Connected")
        self.assertEqual(provider.level, "unknown")

    def test_missing_key_is_not_configured_and_not_red(self):
        provider = self.build(api_key_present=False)["provider"]
        self.assertEqual(provider.state, "Not configured")
        self.assertNotEqual(provider.level, "error")

    def test_voice_states(self):
        self.assertEqual(self.build(muted=True)["voice"].state, "Muted")
        self.assertEqual(self.build(paused=True)["voice"].state, "Paused")
        self.assertEqual(self.build(ui_state="LISTENING")["voice"].state, "Listening")
        self.assertEqual(self.build(ui_state="SPEAKING")["voice"].state, "Ready")

    def test_microphone_permission_is_never_claimed_verified(self):
        self.assertIn("doğrulanmadı", self.build()["voice"].detail)

    def test_workspace_and_scheduler(self):
        self.assertEqual(self.build(workspace_roots=2)["workspace"].state, "Mounted")
        self.assertEqual(
            self.build(workspace_roots=0)["workspace"].state, "Not configured"
        )
        self.assertEqual(
            self.build(routines_enabled=True)["scheduler"].state, "Enabled"
        )
        off = self.build(routines_enabled=False)["scheduler"]
        self.assertEqual(off.state, "Disabled")
        self.assertNotEqual(off.level, "error")

    def test_tools_registry_is_not_called_verified_without_test_evidence(self):
        tools = self.build()["tools"]
        self.assertNotEqual(tools.state, "Verified")
        self.assertIn("99", tools.detail)
        self.assertEqual(self.build(tools_errors=2)["tools"].level, "error")
        self.assertEqual(self.build(tools_count=None)["tools"].level, "error")

    def test_storage(self):
        self.assertEqual(self.build()["storage"].state, "Available")
        self.assertEqual(self.build(storage_free_gb=0.5)["storage"].state, "Warning")
        self.assertEqual(self.build(storage_writable=False)["storage"].level, "error")
        self.assertEqual(self.build(storage_writable=None)["storage"].level, "unknown")


class OverallTests(unittest.TestCase):
    def overall(self, **kw):
        return components.overall(components.build_components(signals(**kw)))

    def test_never_prints_optimal(self):
        text = self.overall().label
        self.assertNotIn("optimal", text.lower())

    def test_error_dominates(self):
        o = self.overall(ui_state="ERROR")
        self.assertEqual(o.level, "error")
        self.assertEqual(o.label, "Attention needed")

    def test_warning_gives_ready_with_warnings(self):
        o = self.overall(muted=True)
        self.assertEqual(o.level, "warn")
        self.assertEqual(o.label, "Ready with warnings")

    def test_unverifiable_parts_keep_it_from_being_all_green(self):
        # tools registry has no runtime test evidence; mic permission unknown
        o = self.overall()
        self.assertEqual(o.level, "unknown")
        self.assertEqual(o.label, "Partially verified")

    def test_all_green_requires_every_component_ok(self):
        ok = [components.Component(k, k, "Fine", "ok", "") for k in "abc"]
        self.assertEqual(components.overall(ok).label, "All systems ready")

    def test_overall_lists_the_worst_component(self):
        o = self.overall(storage_writable=False)
        self.assertIn("storage", o.detail.lower())

    def test_empty_input_is_not_green(self):
        self.assertEqual(components.overall([]).level, "unknown")


if __name__ == "__main__":
    unittest.main()
