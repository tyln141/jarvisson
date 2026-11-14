"""HUD V2.1 phase C: Settings model (Tk-free) and page (real Tk window).

No real API / microphone / speaker / registry write: device_tools is patched
and config/secret stores are injected or redirected to a temp directory.
"""

import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud import settings_model as sm
from hud import theme
from tests.test_hud_pages_tk import PagesBase
from tests.test_single_window import pump

SECRET = "TESTKEY-not-a-real-secret-123456"  # noqa: S105 - synthetic test value


class FakeBackend:
    """In-memory config + secret store behind SettingsStore."""

    def __init__(self) -> None:
        self.config: dict[str, Any] = {}
        self.secrets: dict[str, str] = {}
        self.events: list[tuple[str, dict]] = []

    def store(self) -> sm.SettingsStore:
        def writer(updates: dict) -> None:
            self.config.update(updates)

        def secret_writer(key: str, value: str) -> None:
            if value:
                self.secrets[key] = value
            else:
                self.secrets.pop(key, None)

        return sm.SettingsStore(
            reader=lambda: dict(self.config),
            writer=writer,
            secret_present=lambda k: k in self.secrets,
            secret_writer=secret_writer,
            audit=lambda event, **f: self.events.append((event, f)),
        )


class SchemaTests(unittest.TestCase):
    def test_nine_sections_in_the_requested_order(self):
        self.assertEqual(
            [t for _k, t in sm.SECTIONS],
            [
                "General", "Appearance", "AI & API", "Voice", "Location",
                "Devices & Monitors", "Security & Permissions", "Integrations",
                "Diagnostics & About",
            ],
        )  # fmt: skip

    def test_every_field_belongs_to_a_section_and_every_section_has_fields(self):
        keys = {k for k, _t in sm.SECTIONS}
        self.assertTrue(all(f.section in keys for f in sm.FIELDS))
        for key in keys:
            self.assertTrue(sm.fields_for(key), key)
        self.assertEqual(len({f.key for f in sm.FIELDS}), len(sm.FIELDS))

    def test_not_implemented_fields_are_never_editable(self):
        flagged = [f for f in sm.FIELDS if f.status == sm.NOT_IMPLEMENTED]
        self.assertGreaterEqual(len(flagged), 5)
        for field in flagged:
            self.assertFalse(sm.is_editable(field), field.key)
        for key in ("windows_startup", "mic_device", "speaker_device", "language"):
            self.assertEqual(sm.BY_KEY[key].status, sm.NOT_IMPLEMENTED)

    def test_voice_list_matches_the_one_the_runtime_uses(self):
        import ui

        self.assertEqual(list(sm.VOICES), list(ui.VOICES))

    def test_secret_fields_are_dpapi_backed(self):
        for field in sm.FIELDS:
            if field.kind == "secret":
                self.assertEqual(field.store, "secret")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.be = FakeBackend()
        self.store = self.be.store()

    def test_load_gives_defaults_and_never_a_secret_value(self):
        self.be.secrets["gemini_api_key"] = SECRET
        values = self.store.load()
        self.assertIs(values["gemini_api_key"], True)  # presence only
        self.assertNotIn(SECRET, repr(values))
        self.assertEqual(values["voice"], "Charon")
        self.assertEqual(values["location.city"], "Ankara")
        self.assertIs(values["feature.routines"], False)

    def test_save_roundtrip_for_config_feature_and_location(self):
        saved = self.store.save({
            "voice": "Puck", "audio_mode": "headset",
            "feature.routines": True, "location.city": "İzmir",
            "location.lat": "38.4237", "location.lon": "27.1428",
            "preferred_editors": "code, notepad",
        })  # fmt: skip
        self.assertEqual(len(saved), 7)
        self.assertEqual(self.be.config["voice"], "Puck")
        self.assertEqual(self.be.config["features"], {"routines": True})
        self.assertEqual(self.be.config["preferred_editors"], ["code", "notepad"])
        self.assertEqual(self.be.config["location"]["source"], "user")
        reloaded = self.store.load()
        self.assertEqual(reloaded["voice"], "Puck")
        self.assertIs(reloaded["feature.routines"], True)
        self.assertEqual(reloaded["location.city"], "İzmir")
        self.assertEqual(reloaded["preferred_editors"], "code, notepad")

    def test_invalid_batch_writes_nothing(self):
        with self.assertRaises(sm.SettingsError):
            self.store.save({"voice": "Puck", "location.lat": "999"})
        self.assertEqual(self.be.config, {})
        with self.assertRaises(sm.SettingsError):
            self.store.save({"voice": "NotAVoice"})
        with self.assertRaises(sm.SettingsError):
            self.store.save({"feature.routines": "yes"})

    def test_cannot_save_unknown_or_not_implemented_settings(self):
        for key in ("windows_startup", "mic_device", "nope", "theme"):
            with self.assertRaises(sm.SettingsError):
                self.store.save({key: "x"})

    def test_ui_cannot_loosen_autonomy(self):
        for level in ("L2", "L3", "l1"):
            with self.assertRaises(sm.SettingsError):
                self.store.save({"autonomy": level})
        self.store.save({"autonomy": "L0"})
        self.assertEqual(self.be.config["autonomy"], "L0")

    def test_policy_and_audit_switches_are_not_user_editable(self):
        for key in (
            "feature.policy_enforce",
            "feature.audit_log",
            "feature.dev_self_modify",
            "policy_enforce",
            "audit_log",
        ):
            with self.assertRaises(sm.SettingsError):
                self.store.save({key: False})

    def test_secret_is_stored_only_in_the_secret_store_and_never_audited(self):
        self.store.save({"gemini_api_key": SECRET, "voice": "Kore"})
        self.assertEqual(self.be.secrets["gemini_api_key"], SECRET)
        self.assertNotIn(SECRET, repr(self.be.config))
        self.assertNotIn(SECRET, repr(self.be.events))
        event, fields = self.be.events[-1]
        self.assertEqual(event, "settings_change")
        self.assertEqual(fields["keys"], ["gemini_api_key", "voice"])

    def test_short_or_whitespace_secret_is_rejected_without_echo(self):
        for bad in ("short", "has space in it 12345"):
            with self.assertRaises(sm.SettingsError) as ctx:
                self.store.save({"gemini_api_key": bad})
            self.assertNotIn(bad, str(ctx.exception))
        self.assertEqual(self.be.secrets, {})

    def test_unreadable_secret_storage_is_not_verified_not_a_crash(self):
        def broken(_key):
            raise OSError("no dpapi")

        store = sm.SettingsStore(reader=lambda: {}, secret_present=broken)
        self.assertIsNone(store.load()["gemini_api_key"])
        self.assertIn("Not verified", store.secret_state("gemini_api_key"))

    def test_clear_secret_and_location_reset(self):
        self.be.secrets["youtube_api_key"] = SECRET
        self.store.clear_secret("youtube_api_key")
        self.assertNotIn("youtube_api_key", self.be.secrets)
        with self.assertRaises(sm.SettingsError):
            self.store.clear_secret("voice")
        self.store.save({"location.city": "İzmir"})
        self.store.reset_location()
        self.assertEqual(self.store.load()["location.city"], "Ankara")

    def test_secret_state_reports_presence_or_env_override(self):
        self.assertEqual(self.store.secret_state("gemini_api_key"), "Kayıtlı değil")
        self.be.secrets["gemini_api_key"] = SECRET
        self.assertEqual(self.store.secret_state("gemini_api_key"), "Kayıtlı")
        with patch.dict("os.environ", {"JARVIS_GEMINI_API_KEY": "x" * 12}):
            self.assertIn("Ortam", self.store.secret_state("gemini_api_key"))

    def test_defaults_exclude_secrets(self):
        defaults = self.store.defaults()
        self.assertNotIn("gemini_api_key", defaults)
        self.assertEqual(defaults["voice"], "Charon")
        self.assertEqual(defaults["location.city"], "Ankara")


class RealConfigCompatibilityTests(unittest.TestCase):
    """Settings written through the real app_config come back on 'restart'."""

    def test_values_survive_a_fresh_load_and_feed_the_real_readers(self):
        import app_config
        from core import features
        from engines.local.profile import load_profile

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with (
                patch.object(app_config, "USER_CONFIG_DIR", directory),
                patch.object(app_config, "USER_CONFIG_PATH", directory / "config.json"),
                patch.dict("os.environ", {}, clear=False),
            ):
                store = sm.SettingsStore(
                    secret_present=lambda _k: False, secret_writer=lambda *_a: None
                )
                store.save({
                    "voice": "Aoede", "feature.strict_writes": True,
                    "location.city": "Bursa", "location.lat": "40.19",
                    "location.lon": "29.06", "autonomy": "L0",
                })  # fmt: skip
                self.assertEqual(app_config.get_app_config_value("voice"), "Aoede")
                self.assertEqual(app_config.get_app_config_value("autonomy"), "L0")
                self.assertTrue(features.is_enabled("strict_writes"))
                self.assertEqual(load_profile().city, "Bursa")
                again = sm.SettingsStore(
                    secret_present=lambda _k: False, secret_writer=lambda *_a: None
                ).load()
                self.assertEqual(again["voice"], "Aoede")
                self.assertEqual(again["location.city"], "Bursa")


class InfoTests(unittest.TestCase):
    def test_info_lines_come_from_real_sources(self):
        from hud import settings_page as sp

        vm = MagicMock()
        vm.autonomy.return_value = {"level": "L1", "strict_writes": False}
        self.assertIn("L1", sp.info_lines("approvals", vm)[0])
        self.assertIn("Açık", sp.info_lines("policy_enforce", vm)[0])
        with patch("engines.system.monitors.list_monitors", return_value=[]):
            self.assertEqual(sp.info_lines("monitors", vm), ["Monitör algılanmadı"])
        with patch("engines.system.monitors.list_monitors", side_effect=OSError):
            self.assertIn("Unavailable", sp.info_lines("monitors", vm)[0])
        with patch(
            "hud.device_tools.windows_startup_state", return_value="unavailable"
        ):
            self.assertIn("salt okunur", sp.info_lines("windows_startup", vm)[0])

    def test_startup_state_never_raises(self):
        from hud import device_tools

        self.assertIn(
            device_tools.windows_startup_state(),
            {"registered", "not registered", "unavailable"},
        )

    def test_peak_level(self):
        from hud import device_tools

        self.assertEqual(device_tools.peak_level(b""), 0.0)
        self.assertAlmostEqual(
            device_tools.peak_level((16384).to_bytes(2, "little", signed=True)), 0.5
        )


class SettingsPageTests(PagesBase):
    def setUp(self):
        super().setUp()
        self.be = FakeBackend()
        self.page = self.center.settings_page
        self.page.store = self.be.store()
        self.center.show_page("settings")
        self.page.reload()
        pump(self.ui.root, 0.1)

    def labels(self):
        found = []

        def walk(widget):
            if isinstance(widget, tk.Label):
                found.append(str(widget.cget("text")))
            for child in widget.winfo_children():
                walk(child)

        walk(self.page.form)
        return " | ".join(found)

    def test_stores_are_read_only_when_the_page_is_first_shown(self):
        fresh = self.make_center()
        self.assertFalse(fresh.settings_page.loaded)
        fresh.show_page("tools")
        self.assertFalse(fresh.settings_page.loaded)
        fresh.settings_page.store = self.be.store()
        fresh.show_page("settings")
        self.assertTrue(fresh.settings_page.loaded)

    def test_left_list_has_nine_sections_and_each_renders(self):
        self.assertEqual(len(self.page.section_buttons), 9)
        for key, title in sm.SECTIONS:
            with self.subTest(section=key):
                self.page.section_buttons[key].invoke()
                pump(self.ui.root, 0.05)
                self.assertEqual(str(self.page.heading.cget("text")), title)
                self.assertTrue(self.page.form.winfo_children())

    def test_every_field_shows_its_description_and_status(self):
        for key, _title in sm.SECTIONS:
            self.page.show_section(key)
            text = self.labels()
            for field in sm.fields_for(key):
                self.assertIn(field.label, text, field.key)
                self.assertIn(field.status, text, field.key)

    def test_not_implemented_settings_are_marked_and_have_no_input(self):
        self.page.show_section("security")
        self.assertIn("Not implemented", self.labels())
        self.page.show_section("voice")
        self.assertIn("Not implemented", self.labels())
        for key in ("mic_device", "speaker_device"):
            kinds = {type(w).__name__ for w in _walk(self.page.cards[key])}
            self.assertFalse(kinds & {"Entry", "Combobox", "Checkbutton"})

    def test_editing_marks_unsaved_and_cancel_restores(self):
        self.page.show_section("voice")
        self.assertEqual(str(self.page.save_button.cget("state")), "disabled")
        self.page.vars["voice"].set("Puck")
        pump(self.ui.root, 0.05)
        self.assertEqual(str(self.page.save_button.cget("state")), "normal")
        self.assertIn("Kaydedilmemiş", str(self.page.message.cget("text")))
        self.assertIn("●", str(self.page.section_buttons["voice"].cget("text")))
        self.page.cancel()
        self.assertEqual(self.page.vars["voice"].get(), "Charon")
        self.assertNotIn("●", str(self.page.section_buttons["voice"].cget("text")))

    def test_save_persists_and_reports_success_and_restart_need(self):
        self.page.show_section("voice")
        self.page.vars["voice"].set("Puck")
        self.page.save()
        self.assertEqual(self.be.config["voice"], "Puck")
        message = str(self.page.message.cget("text"))
        self.assertIn("Kaydedildi", message)
        self.assertIn("Yeniden başlatma", message)
        self.assertEqual(str(self.page.save_button.cget("state")), "disabled")

    def test_invalid_value_shows_an_error_and_saves_nothing(self):
        self.page.show_section("location")
        self.page.vars["location.lat"].set("abc")
        self.page.save()
        self.assertEqual(self.be.config, {})
        self.assertIn("Kaydedilemedi", str(self.page.message.cget("text")))
        colour = str(self.page.message.cget("fg")).lower()
        self.assertEqual(colour, theme.DANGER.lower())

    def test_backend_failure_is_reported_without_the_value(self):
        self.page.show_section("ai_api")
        self.page.vars["gemini_api_key"].set(SECRET)
        with patch.object(self.page.store, "save", side_effect=OSError(SECRET)):
            self.page.save()
        text = str(self.page.message.cget("text"))
        self.assertIn("OSError", text)
        self.assertNotIn(SECRET, text)

    def test_secret_entry_is_masked_and_never_prefilled(self):
        self.be.secrets["gemini_api_key"] = SECRET
        self.page.reload()
        self.page.show_section("ai_api")
        entries = [w for w in _walk(self.page.form) if isinstance(w, tk.Entry)]
        masked = [e for e in entries if str(e.cget("show"))]
        self.assertTrue(masked)
        for entry in masked:
            self.assertEqual(entry.get(), "")
        self.assertNotIn(SECRET, self.labels())
        self.assertIn("Kayıtlı", self.labels())
        self.page.vars["gemini_api_key"].set(SECRET)
        self.page.save()
        self.assertEqual(self.page.vars["gemini_api_key"].get(), "")  # cleared
        self.assertEqual(self.be.secrets["gemini_api_key"], SECRET)

    def test_removing_a_key_asks_first(self):
        self.be.secrets["youtube_api_key"] = SECRET
        with patch("hud.settings_page.messagebox.askyesno", return_value=False) as ask:
            self.page.remove_secret("youtube_api_key")
        ask.assert_called_once()
        self.assertIn("youtube_api_key", self.be.secrets)
        with patch("hud.settings_page.messagebox.askyesno", return_value=True):
            self.page.remove_secret("youtube_api_key")
        self.assertNotIn("youtube_api_key", self.be.secrets)

    def test_restore_defaults_stages_and_needs_save(self):
        self.be.config["voice"] = "Kore"
        self.page.reload()
        self.page.show_section("voice")
        with patch("hud.settings_page.messagebox.askyesno", return_value=True):
            self.page.restore_defaults()
        self.assertEqual(self.page.vars["voice"].get(), "Charon")
        self.assertEqual(self.be.config["voice"], "Kore")  # not persisted yet
        self.page.save()
        self.assertEqual(self.be.config["voice"], "Charon")

    def test_api_test_needs_approval_and_never_runs_when_declined(self):
        self.page.show_section("ai_api")
        with (
            patch("hud.settings_page.messagebox.askyesno", return_value=False),
            patch("hud.device_tools.test_gemini_connection") as call,
        ):
            self.page.test_api()
            pump(self.ui.root, 0.3)
        call.assert_not_called()

    def test_api_test_runs_after_approval_and_reports_without_the_key(self):
        with (
            patch("hud.settings_page.messagebox.askyesno", return_value=True),
            patch("app_config.get_app_config_value", return_value=SECRET),
            patch(
                "hud.device_tools.test_gemini_connection",
                return_value={"ok": False, "error": "ClientError"},
            ) as call,
        ):
            self.page.test_api()
            pump(self.ui.root, 0.6)
        call.assert_called_once_with(SECRET)
        text = str(self.page.message.cget("text"))
        self.assertIn("başarısız", text)
        self.assertNotIn(SECRET, text)

    def test_mic_and_speaker_tests_need_explicit_approval(self):
        with (
            patch("hud.settings_page.messagebox.askyesno", return_value=False),
            patch("hud.device_tools.mic_test") as mic,
            patch("hud.device_tools.speaker_test") as speaker,
        ):
            self.page.test_mic()
            self.page.test_speaker()
            pump(self.ui.root, 0.3)
        mic.assert_not_called()
        speaker.assert_not_called()
        with (
            patch("hud.settings_page.messagebox.askyesno", return_value=True),
            patch("hud.device_tools.mic_test", return_value={"ok": True, "peak": 0.2}),
            patch("hud.device_tools.speaker_test", return_value={"ok": True}),
        ):
            self.page.test_mic()
            pump(self.ui.root, 0.6)
            self.assertIn("Mikrofon: çalışıyor", str(self.page.message.cget("text")))
            self.page.test_speaker()
            pump(self.ui.root, 0.6)
            self.assertIn("Hoparlör", str(self.page.message.cget("text")))

    def test_device_failure_is_reported_as_unavailable(self):
        with (
            patch("hud.settings_page.messagebox.askyesno", return_value=True),
            patch(
                "hud.device_tools.mic_test",
                return_value={"ok": False, "error": "OSError"},
            ),
        ):
            self.page.test_mic()
            pump(self.ui.root, 0.6)
        self.assertIn("Unavailable", str(self.page.message.cget("text")))

    def test_listing_audio_devices_opens_no_stream_and_shows_the_result(self):
        listing = {"inputs": ["Mik A"], "outputs": ["Hop B"],
                   "default_input": "Mik A", "default_output": "Hop B"}  # fmt: skip
        with patch("hud.device_tools.list_audio_devices", return_value=listing):
            self.page.list_audio()
        text = self.labels()
        self.assertIn("Mik A", text)
        self.assertIn("Hop B", text)

    def test_location_reset_asks_first(self):
        self.page.store.save({"location.city": "İzmir"})
        with patch("hud.settings_page.messagebox.askyesno", return_value=False):
            self.page.reset_location()
        self.assertEqual(self.be.config["location"]["city"], "İzmir")
        with patch("hud.settings_page.messagebox.askyesno", return_value=True):
            self.page.reset_location()
        self.assertEqual(self.page.vars["location.city"].get(), "Ankara")

    def test_monitor_move_uses_the_real_callback(self):
        moved = MagicMock()
        page = self.center.settings_page
        mon = MagicMock(index=2)
        mon.describe.return_value = "Monitör 2"
        page.monitors_provider = lambda: [mon]
        page.on_move_monitor = moved
        page.show_section("devices")
        page.move_window()
        moved.assert_called_once_with(2)

    def test_layout_survives_resizing(self):
        self.page.show_section("ai_api")
        for width in (1500, 980):
            self.center.win.geometry(f"{width}x700")
            pump(self.ui.root, 0.2)
            self.assertGreaterEqual(self.page.canvas.winfo_width(), 300)
            self.assertEqual(
                self.page.form.winfo_width(), self.page.canvas.winfo_width()
            )
        labels = [w for w in self.page._wrap if w.winfo_exists()]
        wraps = [int(str(w.cget("wraplength"))) for w in labels]
        self.assertTrue(wraps)
        self.assertLess(max(wraps), 1000)

    def test_page_uses_the_phase_a_theme_tokens(self):
        self.assertEqual(str(self.page.cget("bg")).lower(), theme.BG.lower())
        self.assertEqual(
            str(self.page.save_button.cget("bg")).lower(), theme.PRIMARY.lower()
        )

    def test_stop_button_and_banner_stay_available_on_settings(self):
        self.center.stop_button.invoke()
        self.stop.assert_called_once()


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


if __name__ == "__main__":
    unittest.main()
