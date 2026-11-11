import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import runtime as rt_module
from core.dynamic_tools import discover, register_all
from core.tool_registry import ToolRegistry
from engines.system.monitors import Monitor
from hud.control_center import ControlCenter, pick_monitor_geometry
from hud.viewmodel import HudViewModel


def make_runtime(directory: str):
    registry = ToolRegistry()
    register_all(registry, discover("tools").tools)
    return rt_module.build_runtime(registry, project_dir=Path(directory), data_dir=Path(directory) / "data",
                                   backend=lambda m, p, s: ("{}", 1, 1))


class ViewModelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.runtime = make_runtime(self.dir.name)
        self.addCleanup(self.runtime.close)
        self.ui = SimpleNamespace(_jarvis_state="LISTENING", approval_meta={"r1": ("Onay: shell", "ayrıntı")})
        self.vm = HudViewModel(self.runtime, self.ui)

    def test_tasks_progress_and_cancel(self):
        job_id = self.runtime.store.create("x", "uzun görev", {}, 5, "default")
        self.runtime.store.set_status(job_id, "running")
        self.runtime.store.update_progress(job_id, 0.4, "yarı yolda")
        active = self.vm.active_tasks()
        self.assertEqual([t["id"] for t in active], [job_id])
        self.assertEqual(active[0]["progress"], 0.4)
        self.assertEqual(active[0]["status_tr"], "çalışıyor")
        self.runtime.store.set_status(job_id, "cancelled")
        self.assertEqual(self.vm.active_tasks(), [])
        self.assertEqual(self.vm.previous_tasks()[0]["status"], "cancelled")

    def test_pending_approvals_and_status(self):
        self.assertEqual(self.vm.pending_approvals(), [("Onay: shell", "ayrıntı")])
        status = self.vm.status()
        self.assertEqual(status["state"], "LISTENING")
        self.assertEqual(status["approvals"], 1)
        self.assertIn(status["budget_level"], {"ok", "warn", "stop"})

    def test_live_usage_status_unknown_and_not_in_budget(self):
        from unittest.mock import patch

        from core import live_usage
        live_usage.reset_for_tests()
        before = self.vm.status()
        self.assertEqual(before["live_usage"]["state"], "gözlemleniyor")
        self.assertIn("doğrulanmadı", before["live_usage"]["text"])
        with patch.dict(os.environ, {"JARVIS_DATA_DIR": self.dir.name}):
            live_usage.observe("c", SimpleNamespace(usage_metadata=SimpleNamespace(total_token_count=12345)))
            live_usage.flush()
            after = self.vm.status()
        fields = after["live_usage"]["fields"]
        self.assertEqual(fields["total_token_count"], 12345)
        self.assertEqual(fields["prompt_token_count"], "bilinmiyor")
        self.assertEqual((after["budget_ratio"], after["budget_level"]),
                         (before["budget_ratio"], before["budget_level"]))
        with patch.dict(os.environ, {"JARVIS_FEATURE_LIVE_USAGE": "0"}):
            self.assertEqual(self.vm.status()["live_usage"]["state"], "kapalı")
        live_usage.reset_for_tests()

    def test_project_memory_scoped_and_untrusted_marked(self):
        self.runtime.state["active_project"] = "demo"
        self.runtime.memory.put("project:demo", "stil", "turuncu", source="model")
        self.assertIn("doğrulanmamış", self.vm.project_memory()[0])
        self.runtime.state["active_project"] = "other"
        self.assertEqual(self.vm.project_memory(), [])

    def test_skill_quarantine_then_approve_from_hud(self):
        skill = Path(self.dir.name) / "skills" / "demo"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Demo\nYönerge.", encoding="utf-8")
        (skill / "manifest.json").write_text('{"name":"demo","version":"1","description":"d","triggers":["demo"],"tools":[]}',
                                              encoding="utf-8")
        self.assertEqual(self.vm.skills()[0]["state"], "quarantined")
        self.assertTrue(self.vm.approve_skill("demo"))
        self.assertEqual(self.vm.skills()[0]["state"], "approved")

    def test_chat_is_bounded(self):
        vm = HudViewModel(self.runtime, self.ui, history=3)
        for i in range(10):
            vm.add_chat(str(i))
        self.assertEqual(list(vm.chat), ["7", "8", "9"])


class PlacementTests(unittest.TestCase):
    def test_prefers_secondary_monitor(self):
        a = Monitor(1, "a", True, 0, 0, 1920, 1080, 0, 0, 1920, 1040, 1.0)
        b = Monitor(2, "b", False, 1920, 0, 1920, 1080, 1920, 0, 1920, 1080, 1.0)
        geo = pick_monitor_geometry([a, b], 1280, 780)
        self.assertEqual(geo, "1280x780+2240+150")
        self.assertTrue(pick_monitor_geometry([a], 1280, 780).endswith("+320+130"))
        self.assertEqual(pick_monitor_geometry([], 100, 100), "100x100+60+60")


class TkSmokeTests(unittest.TestCase):
    def test_control_center_renders_and_buttons_work(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        root.withdraw()
        directory = tempfile.TemporaryDirectory()
        runtime = make_runtime(directory.name)
        sent, stopped = [], []
        try:
            ui = SimpleNamespace(_jarvis_state="THINKING", approval_meta={})
            job_id = runtime.store.create("x", "render testi", {}, 5, "default")
            runtime.store.set_status(job_id, "running")
            center = ControlCenter(root, HudViewModel(runtime, ui), on_command=sent.append,
                                   on_stop=lambda: stopped.append(1), monitors_provider=lambda: [])
            center.add_chat("Siz: merhaba")
            center._refresh()
            for _ in range(5):
                root.update()
                time.sleep(0.05)
            self.assertIn("Siz: merhaba", center.chat_box.get(0, "end"))
            self.assertTrue(any("render testi" in row for row in center.task_box.get(0, "end")))
            center.task_box.selection_set(0)
            center._cancel_selected()
            self.assertEqual(runtime.store.get(job_id)["status"], "cancelled")
            center.entry.insert(0, "selam")
            center._submit()
            self.assertEqual(sent, ["selam"])
            center.close()
        finally:
            runtime.close()
            root.destroy()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
