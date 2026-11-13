"""Memory system (plan 8.3): bounded prompt injection, approvable learnings, safe migration, HUD API."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.memory_migration import migrate
from core.memory_store import MemoryStore
from memory.memory_manager import format_memory_for_prompt


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.store = MemoryStore(self.dir / "m.db")
        self.addCleanup(self.store.close)


class PromptInjectionTests(unittest.TestCase):
    def memory(self, notes=0):
        return {
            "identity": {"name": {"value": "Tayla"}},
            "preferences": {"dil": {"value": "Türkçe"}},
            "projects": {"jarvis": {"value": "asistan projesi"}},
            "notes": {f"n{i}": {"value": "not " * 40} for i in range(notes)},
            "whatsapp_contacts": {f"kisi{i}": {"value": f"+90555000{i:04d}", "display_name": f"Kişi {i}"}
                                  for i in range(40)},
        }

    def test_output_is_bounded(self):
        text = format_memory_for_prompt(self.memory(notes=500), max_chars=2000)
        self.assertLessEqual(len(text), 2100)

    def test_important_categories_come_first_and_survive_the_cap(self):
        text = format_memory_for_prompt(self.memory(notes=500), max_chars=800)
        self.assertIn("identity/name: Tayla", text)
        self.assertIn("preferences/dil: Türkçe", text)
        self.assertLess(text.index("identity/"), text.index("notes/"))

    def test_contacts_never_enter_the_prompt_only_a_count_does(self):
        text = format_memory_for_prompt(self.memory())
        self.assertNotIn("+90555", text)
        self.assertNotIn("Kişi 3", text)
        self.assertIn("40", text)
        self.assertIn("whatsapp", text.lower())

    def test_truncation_is_announced(self):
        text = format_memory_for_prompt(self.memory(notes=500), max_chars=800)
        self.assertIn("daha", text)

    def test_long_values_are_shortened(self):
        text = format_memory_for_prompt({"notes": {"k": {"value": "x" * 5000}}})
        self.assertLess(len(text), 600)

    def test_empty_memory(self):
        self.assertEqual(format_memory_for_prompt({}), "")


class LearningTests(Base):
    def test_agent_entries_are_pending_until_approved(self):
        self.store.put("project:a", "task/1", "hedef → sonuç", kind="task", source="agent", ttl_days=30)
        self.store.put("project:a", "stil", "turuncu", source="user")
        pending = self.store.pending(["project:a"])
        self.assertEqual([p["key"] for p in pending], ["task/1"])

    def test_approve_promotes_to_trusted_without_expiry(self):
        self.store.put("project:a", "task/1", "sonuç", kind="task", source="agent", ttl_days=30)
        self.assertTrue(self.store.promote("project:a", "task/1"))
        row = self.store.list("project:a")[0]
        self.assertEqual(row["trust"], "trusted")
        self.assertIsNone(row["ttl"])
        self.assertEqual(self.store.pending(["project:a"]), [])

    def test_promote_unknown_key(self):
        self.assertFalse(self.store.promote("project:a", "yok"))

    def test_orchestrator_learning_masks_secrets(self):
        from core.orchestrator import Orchestrator
        orch = Orchestrator.__new__(Orchestrator)
        orch.memory = self.store
        orch.active_scope = lambda: "project:a"
        ctx = SimpleNamespace(id="j1", goal="GEMINI_API_KEY=AIzaSyA1234567890abcdefghijklmnop kullan")
        orch._remember(ctx, "tamam token=sk-abcdefghijklmnop12345678")  # pyright: ignore[reportArgumentType]
        text = self.store.list("project:a")[0]["value"]
        self.assertNotIn("AIzaSyA1234567890", text)
        self.assertNotIn("sk-abcdefghijklmnop", text)
        self.assertEqual(self.store.list("project:a")[0]["trust"], "untrusted")


class MigrationTests(Base):
    def source(self, data):
        path = self.dir / "memory.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_backup_then_migrate_then_marker(self):
        src = self.source({"identity": {"name": {"value": "Tayla"}}, "notes": {"a": {"value": "x"}}})
        report = migrate(self.store, src, self.dir / "data")
        self.assertEqual(report.status, "migrated")
        self.assertEqual(report.migrated, 2)
        self.assertTrue(report.backup and report.backup.read_bytes() == src.read_bytes())
        self.assertEqual({r["key"] for r in self.store.list("global")}, {"identity/name", "notes/a"})
        self.assertEqual(src.read_text(encoding="utf-8"), json.dumps({"identity": {"name": {"value": "Tayla"}},
                                                                      "notes": {"a": {"value": "x"}}}))

    def test_unchanged_source_is_not_migrated_again_so_deletions_stick(self):
        src = self.source({"notes": {"a": {"value": "x"}}})
        migrate(self.store, src, self.dir / "data")
        self.store.delete("global", "notes/a")
        again = migrate(self.store, src, self.dir / "data")
        self.assertEqual(again.status, "unchanged")
        self.assertEqual(self.store.list("global"), [])

    def test_existing_store_values_are_never_overwritten(self):
        self.store.put("global", "notes/a", "yeni değer", source="user")
        src = self.source({"notes": {"a": {"value": "eski değer"}, "b": {"value": "y"}}})
        report = migrate(self.store, src, self.dir / "data")
        self.assertEqual(report.migrated, 1)
        self.assertEqual(report.skipped_existing, 1)
        values = {r["key"]: r["value"] for r in self.store.list("global")}
        self.assertEqual(values["notes/a"], "yeni değer")

    def test_changed_source_adds_only_new_keys(self):
        src = self.source({"notes": {"a": {"value": "x"}}})
        migrate(self.store, src, self.dir / "data")
        src.write_text(json.dumps({"notes": {"a": {"value": "x"}, "b": {"value": "y"}}}), encoding="utf-8")
        report = migrate(self.store, src, self.dir / "data")
        self.assertEqual((report.status, report.migrated), ("migrated", 1))

    def test_corrupt_or_missing_source_changes_nothing(self):
        bad = self.dir / "memory.json"
        bad.write_text("{kırık", encoding="utf-8")
        self.assertEqual(migrate(self.store, bad, self.dir / "data").status, "corrupt_source")
        self.assertEqual(migrate(self.store, self.dir / "yok.json", self.dir / "data").status, "no_source")
        self.assertEqual(self.store.list("global"), [])
        self.assertTrue(bad.exists())

    def test_contacts_are_not_migrated_into_the_store(self):
        src = self.source({"whatsapp_contacts": {"anne": {"value": "+905551112233"}}})
        migrate(self.store, src, self.dir / "data")
        self.assertEqual(self.store.list("global"), [])


class HudMemoryApiTests(Base):
    def vm(self):
        from hud.viewmodel import HudViewModel
        vm = HudViewModel.__new__(HudViewModel)
        vm.runtime = SimpleNamespace(memory=self.store, active_scope=lambda: "project:a")
        return vm

    def test_items_show_trust_badge_and_search(self):
        self.store.put("project:a", "stil", "turuncu tema", source="user")
        self.store.put("project:a", "ipucu", "mavi tema", source="model")
        self.store.put("global", "ad", "Tayla", source="user")
        items = self.vm().memory_items()
        by_key = {i["key"]: i for i in items}
        self.assertTrue(by_key["stil"]["trusted"])
        self.assertFalse(by_key["ipucu"]["trusted"])
        self.assertIn("ad", by_key)
        found = self.vm().memory_items("mavi")
        self.assertEqual([i["key"] for i in found], ["ipucu"])

    def test_pending_approve_and_delete(self):
        self.store.put("project:a", "task/9", "bir şey öğrendi", kind="task", source="agent", ttl_days=30)
        vm = self.vm()
        self.assertEqual([p["key"] for p in vm.memory_pending()], ["task/9"])
        self.assertTrue(vm.memory_approve("project:a", "task/9"))
        self.assertEqual(vm.memory_pending(), [])
        self.assertTrue(vm.memory_delete("project:a", "task/9"))
        self.assertEqual(self.store.list("project:a"), [])

    def test_only_known_scopes_can_be_touched(self):
        self.store.put("project:other", "k", "v", source="user")
        vm = self.vm()
        self.assertFalse(vm.memory_delete("project:other", "k"))
        self.assertFalse(vm.memory_approve("project:other", "k"))
        self.assertEqual(len(self.store.list("project:other")), 1)


if __name__ == "__main__":
    unittest.main()
