import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


class MemoryIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.file = Path(self.directory.name) / "memory.json"
        patcher = patch.object(mm, "MEMORY_FILE", self.file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_write_is_atomic_and_leaves_no_temp_file(self):
        mm.update_memory({"notes": {"a": {"value": "1"}}})
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8"))["notes"]["a"]["value"], "1")
        self.assertEqual([p.name for p in Path(self.directory.name).iterdir()], ["memory.json"])

    def test_corrupt_file_is_quarantined_not_destroyed(self):
        self.file.write_text('{"notes": {"important": {"value": "keep me"', encoding="utf-8")
        mm.update_memory({"notes": {"new": {"value": "x"}}})
        kept = list(Path(self.directory.name).glob("memory.json.corrupt-*"))
        self.assertEqual(len(kept), 1)
        self.assertIn("keep me", kept[0].read_text(encoding="utf-8"))
        self.assertEqual(mm.load_memory()["notes"]["new"]["value"], "x")

    def test_non_dict_json_counts_as_corrupt(self):
        self.file.write_text("[1, 2]", encoding="utf-8")
        mm.update_memory({"notes": {"k": {"value": "v"}}})
        self.assertEqual(len(list(Path(self.directory.name).glob("memory.json.corrupt-*"))), 1)

    def test_load_memory_on_corrupt_file_does_not_modify_it(self):
        self.file.write_text("{broken", encoding="utf-8")
        self.assertEqual(mm.load_memory(), {})
        self.assertEqual(self.file.read_text(encoding="utf-8"), "{broken")

    def test_save_user_memory_validates_category_and_sizes(self):
        self.assertEqual(mm.save_user_memory("notes", "k", "v"), "ok")
        self.assertTrue(mm.save_user_memory("whatsapp_contacts", "anne", "+900").startswith("Hata"))
        self.assertTrue(mm.save_user_memory("system_prompt", "k", "v").startswith("Hata"))
        self.assertTrue(mm.save_user_memory("notes", "", "v").startswith("Hata"))
        mm.save_user_memory("notes", "k" * 500, "v" * 5000)
        notes = mm.load_memory()["notes"]
        self.assertIn("k" * mm.MAX_KEY_LENGTH, notes)
        self.assertEqual(len(notes["k" * mm.MAX_KEY_LENGTH]["value"]), mm.MAX_VALUE_LENGTH)
        self.assertNotIn("whatsapp_contacts", mm.load_memory())

    def test_control_characters_are_stripped(self):
        mm.save_user_memory("notes", "k", "a\x00b\x07c\nd")
        self.assertEqual(mm.load_memory()["notes"]["k"]["value"], "abc d")

    def test_fuzzy_delete_never_touches_whatsapp_contacts(self):
        mm.update_memory({"whatsapp_contacts": {"anne": {"value": "+905551112233", "display_name": "Anne"}}})
        self.assertIn("bulamadim", mm.delete_memory(match_text="anne"))
        self.assertIn("anne", mm.load_memory()["whatsapp_contacts"])
        # explicit category+key still works
        self.assertIn("kaldirildi", mm.delete_memory("whatsapp_contacts", "anne"))

    def test_concurrent_updates_do_not_lose_entries(self):
        def worker(i):
            mm.save_user_memory("notes", f"key{i}", f"v{i}")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(mm.load_memory()["notes"]), 16)


if __name__ == "__main__":
    unittest.main()
