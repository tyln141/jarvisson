"""Social platform gate (Phase 8): mock connectors only; one hash-bound, single-use, private-by-default path."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.creator import drafts
from engines.creator.platforms import (PLATFORM_ORDER, MockConnector, PlatformError, PublishGate, PublishPayload,
                                       default_registry, platform_status)


def payload(**kw):
    base = {"platform": "x", "title": "Başlık", "description": "açıklama", "privacy": "private",
            "media_path": "klip.mp4", "content_hash": "a" * 64}
    base.update(kw)
    return PublishPayload(**base)


class Base(unittest.TestCase):
    def setUp(self):
        self.connector = MockConnector("x")
        self.gate = PublishGate({"x": self.connector})

    def confirm(self, prepared, **kw):
        data = {"token": prepared.token, "title": prepared.payload.title, "privacy": prepared.payload.privacy}
        data.update(kw)
        return data


class GateTests(Base):
    def test_happy_path_publishes_once_through_the_connector(self):
        prepared = self.gate.prepare(payload())
        remote = self.gate.publish(prepared.token, self.confirm(prepared))
        self.assertEqual(remote, "mock-1")
        self.assertEqual(len(self.connector.published), 1)

    def test_nothing_is_published_by_prepare(self):
        self.gate.prepare(payload())
        self.assertEqual(self.connector.published, [])

    def test_token_is_single_use(self):
        prepared = self.gate.prepare(payload())
        self.gate.publish(prepared.token, self.confirm(prepared))
        with self.assertRaises(PlatformError):
            self.gate.publish(prepared.token, self.confirm(prepared))
        self.assertEqual(len(self.connector.published), 1)

    def test_unknown_or_wrong_token(self):
        prepared = self.gate.prepare(payload())
        with self.assertRaises(PlatformError):
            self.gate.publish("x" * 64, self.confirm(prepared, token="x" * 64))
        with self.assertRaises(PlatformError):
            self.gate.publish(prepared.token, self.confirm(prepared, token="y" * 64))
        self.assertEqual(self.connector.published, [])

    def test_confirmation_must_match_title_and_privacy(self):
        prepared = self.gate.prepare(payload())
        with self.assertRaises(PlatformError):
            self.gate.publish(prepared.token, self.confirm(prepared, title="Başka"))
        with self.assertRaises(PlatformError):
            self.gate.publish(prepared.token, self.confirm(prepared, privacy="public"))
        self.assertEqual(self.connector.published, [])

    def test_token_changes_with_any_content_field(self):
        base = self.gate.prepare(payload()).token
        for change in ({"title": "x"}, {"description": "y"}, {"privacy": "unlisted"}, {"content_hash": "b" * 64},
                       {"media_path": "baska.mp4"}, {"platform": "linkedin"}):
            other = PublishGate({"x": self.connector, "linkedin": MockConnector("linkedin")})
            self.assertNotEqual(other.prepare(payload(**change)).token, base, change)

    def test_public_needs_an_explicit_acknowledgement(self):
        prepared = self.gate.prepare(payload(privacy="public"))
        with self.assertRaises(PlatformError):
            self.gate.publish(prepared.token, self.confirm(prepared))
        self.assertEqual(self.gate.publish(prepared.token, self.confirm(prepared, public_ack=True)), "mock-1")

    def test_privacy_defaults_to_private_and_unknown_values_are_refused(self):
        self.assertEqual(self.gate.prepare(PublishPayload("x", "t", "", media_path="m", content_hash="h" * 64))
                         .payload.privacy, "private")
        with self.assertRaises(PlatformError):
            self.gate.prepare(payload(privacy="everyone"))

    def test_empty_title_or_missing_hash_is_refused(self):
        with self.assertRaises(PlatformError):
            self.gate.prepare(payload(title=" "))
        with self.assertRaises(PlatformError):
            self.gate.prepare(payload(content_hash=""))

    def test_connector_failure_is_reported_and_the_token_is_not_reusable(self):
        self.connector.fail = True
        prepared = self.gate.prepare(payload())
        with self.assertRaises(PlatformError) as ctx:
            self.gate.publish(prepared.token, self.confirm(prepared))
        self.assertNotIn("secret", str(ctx.exception))
        self.connector.fail = False
        with self.assertRaises(PlatformError):
            self.gate.publish(prepared.token, self.confirm(prepared))


class RegistryTests(unittest.TestCase):
    def test_order_follows_the_plan(self):
        self.assertEqual(PLATFORM_ORDER, ("youtube", "x", "linkedin", "instagram", "tiktok"))

    def test_default_registry_has_no_real_connector(self):
        gate = PublishGate(default_registry())
        for name in PLATFORM_ORDER:
            prepared = gate.prepare(payload(platform=name))
            with self.assertRaises(PlatformError) as ctx:
                gate.publish(prepared.token, {"token": prepared.token, "title": "Başlık", "privacy": "private"})
            self.assertIn("OAuth", str(ctx.exception))

    def test_status_lists_every_platform_as_not_implemented(self):
        text = platform_status()
        for name in PLATFORM_ORDER:
            self.assertIn(name, text)
        self.assertIn("gerçek", text.lower())

    def test_drafts_know_linkedin_too(self):
        self.assertIn("linkedin", drafts.PLATFORMS)

    def test_status_tool_is_read_only_and_there_is_no_publish_tool_for_them(self):
        from core.dynamic_tools import discover
        tools = {t.name: t for t in discover("tools").tools}
        self.assertEqual(tools["platform_status"].risk, "read")
        self.assertFalse([n for n in tools if n.startswith("platform_") and "publish" in n])


if __name__ == "__main__":
    unittest.main()
