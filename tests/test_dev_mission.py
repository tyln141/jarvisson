"""Phase 6: test-driven developer mission — scope, draft, approved diff, tests, rollback, report."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions.proc import ProcResult
from engines.dev import patching
from engines.dev.mission import DevMission, MissionError
from engines.system.files import Workspace

DIFF = """--- a/calc.py
+++ b/calc.py
@@ -1,3 +1,3 @@
 def add(a, b):
-    return a - b
+    return a + b

"""
OTHER = "--- a/other.py\n+++ b/other.py\n@@ -1,1 +1,1 @@\n-x = 1\n+x = 2\n"
OK = ProcResult(0, "OK", "")
FAIL = ProcResult(1, "", "FAILED (failures=1)")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "proj"
        self.root.mkdir()
        self.calc = self.root / "calc.py"
        self.calc.write_text("def add(a, b):\n    return a - b\n\n", encoding="utf-8")
        (self.root / "other.py").write_text("x = 1\n", encoding="utf-8")
        ws = Workspace(lambda: [str(self.root)], lambda r: None, self.base / "j.jsonl")
        self.applier = patching.PatchApplier(ws, self.base / "bak")
        p = patch.object(patching, "JARVIS_ROOT", self.base / "nonexistent-root")
        p.start()
        self.addCleanup(p.stop)
        self.events = []
        self.results = [OK, OK]
        self.cancel = False

    def run_tests(self):
        self.events.append(("tests", self.calc.read_text(encoding="utf-8")))
        return self.results.pop(0) if self.results else OK

    def mission(self, **kw):
        return DevMission(self.applier, self.run_tests, cancelled=lambda: self.cancel, **kw)


class ProposeTests(Base):
    def test_proposal_validates_without_writing(self):
        draft = self.mission().propose("toplama düzelt", ["calc.py"], DIFF)
        self.assertIn("a - b", self.calc.read_text())
        self.assertEqual(draft.files, ["calc.py"])
        self.assertEqual((draft.added, draft.removed), (1, 1))
        self.assertEqual(len(draft.patch_hash), 64)
        self.assertEqual(self.events, [])

    def test_hash_is_stable_for_the_same_patch(self):
        m = self.mission()
        self.assertEqual(m.propose("a", ["calc.py"], DIFF).patch_hash, m.propose("b", ["calc.py"], DIFF).patch_hash)

    def test_scope_is_required_and_enforced(self):
        m = self.mission()
        with self.assertRaises(MissionError):
            m.propose("x", [], DIFF)
        with self.assertRaises(MissionError):
            m.propose("x", ["other.py"], DIFF)
        self.assertEqual(m.propose("x", ["."], DIFF).files, ["calc.py"])

    def test_directory_scope_covers_children_only(self):
        (self.root / "pkg").mkdir()
        (self.root / "pkg" / "m.py").write_text("y = 1\n", encoding="utf-8")
        diff = "--- a/pkg/m.py\n+++ b/pkg/m.py\n@@ -1,1 +1,1 @@\n-y = 1\n+y = 2\n"
        m = self.mission()
        self.assertEqual(m.propose("x", ["pkg"], diff).files, ["pkg/m.py"])
        with self.assertRaises(MissionError):
            m.propose("x", ["pk"], diff)

    def test_traversal_and_absolute_paths_are_refused(self):
        m = self.mission()
        for bad in ("../evil.py", "/etc/passwd", "C:/Windows/x.py"):
            diff = f"--- a/{bad}\n+++ b/{bad}\n@@ -1,1 +1,1 @@\n-a\n+b\n"
            with self.assertRaises((MissionError, patching.PatchError)):
                m.propose("x", ["."], diff)

    def test_file_count_limit(self):
        with self.assertRaises(MissionError):
            self.mission(max_files=1).propose("x", ["."], DIFF + OTHER)

    def test_unappliable_patch_is_rejected_at_proposal(self):
        with self.assertRaises(patching.PatchError):
            self.mission().propose("x", ["."], DIFF.replace("a - b", "a * b"))

    def test_empty_goal_is_refused(self):
        with self.assertRaises(MissionError):
            self.mission().propose("  ", ["calc.py"], DIFF)


class ApplyTests(Base):
    def test_order_is_baseline_then_patch_then_tests(self):
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        report = m.apply(draft.mission_id, draft.patch_hash)
        self.assertEqual(report.status, "passed")
        self.assertIn("a - b", self.events[0][1])   # baseline ran on the unpatched file
        self.assertIn("a + b", self.events[1][1])   # final run on the patched file
        self.assertIn("a + b", self.calc.read_text())

    def test_hash_mismatch_applies_nothing(self):
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        with self.assertRaises(MissionError):
            m.apply(draft.mission_id, "0" * 64)
        self.assertIn("a - b", self.calc.read_text())
        self.assertEqual(self.events, [])

    def test_unknown_mission(self):
        with self.assertRaises(MissionError):
            self.mission().apply("yok", "x")

    def test_cannot_apply_twice(self):
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        m.apply(draft.mission_id, draft.patch_hash)
        with self.assertRaises(MissionError):
            m.apply(draft.mission_id, draft.patch_hash)

    def test_failing_tests_roll_back_and_restore_the_file(self):
        self.results = [OK, FAIL]
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        report = m.apply(draft.mission_id, draft.patch_hash)
        self.assertEqual(report.status, "failed_rolled_back")
        self.assertTrue(report.undone)
        self.assertIn("a - b", self.calc.read_text())

    def test_rollback_can_be_disabled_but_is_reported(self):
        self.results = [OK, FAIL]
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        report = m.apply(draft.mission_id, draft.patch_hash, rollback_on_fail=False)
        self.assertEqual(report.status, "failed_kept")
        self.assertFalse(report.undone)
        self.assertIn("dev_patch_undo", report.text())

    def test_failing_baseline_is_allowed_for_bug_fix_missions(self):
        self.results = [FAIL, OK]
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        report = m.apply(draft.mission_id, draft.patch_hash)
        self.assertEqual(report.status, "passed")
        self.assertFalse(report.baseline_ok)

    def test_cancel_before_start_changes_nothing(self):
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        self.cancel = True
        report = m.apply(draft.mission_id, draft.patch_hash)
        self.assertEqual(report.status, "cancelled")
        self.assertEqual(self.events, [])
        self.assertIn("a - b", self.calc.read_text())

    def test_cancel_after_patch_rolls_back(self):
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)

        def tests_then_cancel():
            self.events.append("t")
            if len(self.events) == 2:
                self.cancel = True
            return OK

        m.run_tests = tests_then_cancel
        report = m.apply(draft.mission_id, draft.patch_hash)
        self.assertEqual(report.status, "cancelled")
        self.assertIn("a - b", self.calc.read_text())

    def test_stale_draft_is_refused_when_the_file_changed(self):
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        self.calc.write_text("def add(a, b):\n    return 0\n\n", encoding="utf-8")
        with self.assertRaises(patching.PatchError):
            m.apply(draft.mission_id, draft.patch_hash)
        self.assertIn("return 0", self.calc.read_text())
        self.assertEqual(self.events, [])

    def test_timeout_counts_as_failure(self):
        self.results = [OK, ProcResult(None, "", "", timed_out=True)]
        m = self.mission()
        draft = m.propose("fix", ["calc.py"], DIFF)
        self.assertEqual(m.apply(draft.mission_id, draft.patch_hash).status, "failed_rolled_back")

    def test_report_names_the_hash_files_and_results(self):
        m = self.mission()
        draft = m.propose("toplama düzelt", ["calc.py"], DIFF)
        text = m.apply(draft.mission_id, draft.patch_hash).text()
        for needle in ("toplama düzelt", "calc.py", draft.patch_hash[:12], "geçti"):
            self.assertIn(needle, text)


class ToolTests(Base):
    def setUp(self):
        super().setUp()
        from tools import dev_tools
        self.T = dev_tools
        ws = self.applier.ws
        for p in (patch.object(dev_tools, "_ws", lambda: ws),
                  patch.object(dev_tools, "_applier", lambda: self.applier),
                  patch.object(dev_tools, "_MISSION", None),
                  patch.object(dev_tools.runner, "run", lambda *a, **k: OK)):
            p.start()
            self.addCleanup(p.stop)

    def propose(self):
        text = self.T.dev_mission_propose({"goal": "fix", "scope": ["calc.py"], "patch": DIFF})
        mission_id = text.split("Görev ")[1].split(":")[0]
        return text, mission_id, text.split("patch_hash=")[1].split(")")[0]

    def test_risks(self):
        from core.dynamic_tools import discover
        tools = {t.name: t for t in discover("tools").tools}
        self.assertEqual(tools["dev_mission_propose"].risk, "read")
        self.assertEqual(tools["dev_mission_apply"].risk, "high")

    def test_propose_shows_the_diff_and_changes_nothing(self):
        text, _mid, digest = self.propose()
        self.assertIn("a + b", text)
        self.assertEqual(len(digest), 64)
        self.assertIn("a - b", self.calc.read_text())

    def test_apply_with_the_right_hash_patches_and_reports(self):
        _t, mid, digest = self.propose()
        text = self.T.dev_mission_apply({"mission_id": mid, "patch_hash": digest, "path": str(self.root)})
        self.assertIn("Testler geçti", text)
        self.assertIn("a + b", self.calc.read_text())

    def test_apply_with_a_wrong_hash_is_refused(self):
        _t, mid, _digest = self.propose()
        text = self.T.dev_mission_apply({"mission_id": mid, "patch_hash": "x", "path": str(self.root)})
        self.assertTrue(text.startswith("Hata"))
        self.assertIn("a - b", self.calc.read_text())

    def test_apply_rejects_disallowed_test_commands(self):
        _t, mid, digest = self.propose()
        text = self.T.dev_mission_apply({"mission_id": mid, "patch_hash": digest, "command": "rm -rf /",
                                         "path": str(self.root)})
        self.assertTrue(text.startswith("Hata"))
        self.assertIn("a - b", self.calc.read_text())


if __name__ == "__main__":
    unittest.main()
