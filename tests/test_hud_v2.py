"""Phase 4: HUD V2 view model, resource sampler, attachments. Tk-free except the smoke test."""

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hud.resources import ResourceSampler, format_resources
from hud.viewmodel import HudViewModel, parse_drop_paths
from tests.test_hud import make_runtime


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.runtime = make_runtime(self.dir.name)
        self.addCleanup(self.runtime.close)
        self.entries = []
        self.ui = SimpleNamespace(_jarvis_state="LISTENING", approval_meta={},
                                  _debug_entries=self.entries)
        self.core = SimpleNamespace(task_manager=None)
        self.vm = HudViewModel(self.runtime, self.ui)

    def goal_job(self, status="running", priority=5, checkpoint=None, goal="hedef"):
        job_id = self.runtime.store.create("goal", goal, {}, priority, "default")
        if status != "queued":
            self.runtime.store.set_status(job_id, "running")
        if checkpoint is not None:
            self.runtime.store.update_progress(job_id, checkpoint=checkpoint)
        if status not in ("queued", "running"):
            self.runtime.store.set_status(job_id, status)
        return job_id


class TaskViewTests(Base):
    def test_queue_is_ordered_by_priority_then_age(self):
        low = self.goal_job("queued", priority=9, goal="low")
        high = self.goal_job("queued", priority=1, goal="high")
        mid = self.goal_job("queued", priority=5, goal="mid")
        self.assertEqual([t["id"] for t in self.vm.queued_tasks()], [high, mid, low])
        self.assertEqual(self.vm.queued_tasks()[0]["priority"], 1)

    def test_running_tasks_are_not_in_the_queue(self):
        self.goal_job("running")
        self.assertEqual(self.vm.queued_tasks(), [])

    def test_task_detail_reports_lifecycle_and_step_status(self):
        plan = [{"id": "s1", "tool": "a", "args": {}}, {"id": "s2", "tool": "b", "args": {}},
                {"id": "s3", "tool": "c", "args": {}}]
        job_id = self.goal_job(checkpoint={"phase": "RUNNING", "plan": plan,
                                           "done": {"s1": "ok"}, "inflight": ["s2"]})
        detail = self.vm.task_detail(job_id) or {}
        self.assertEqual(detail["state"], "RUNNING")
        self.assertEqual([(s["id"], s["status"]) for s in detail["steps"]],
                         [("s1", "tamamlandı"), ("s2", "çalışıyor"), ("s3", "bekliyor")])
        self.assertFalse(detail["paused"])
        self.assertEqual(detail["steps_done"], 1)

    def test_task_detail_for_unknown_and_corrupt_checkpoints(self):
        self.assertIsNone(self.vm.task_detail("yok"))
        job_id = self.goal_job()
        self.runtime.store._db.execute("UPDATE jobs SET checkpoint='{bozuk' WHERE id=?", (job_id,))
        detail = self.vm.task_detail(job_id) or {}
        self.assertEqual(detail["steps"], [])

    def test_task_detail_never_leaks_raw_outputs(self):
        plan = [{"id": "s1", "tool": "a", "args": {"api_key": "AIzaSECRET0123456789"}}]
        job_id = self.goal_job(checkpoint={"phase": "RUNNING", "plan": plan,
                                           "done": {"s1": "gizli çıktı"}})
        self.assertNotIn("AIzaSECRET", json.dumps(self.vm.task_detail(job_id)))
        self.assertNotIn("gizli çıktı", json.dumps(self.vm.task_detail(job_id)))

    def test_pause_resume_and_cancel_via_the_view_model(self):
        job_id = self.goal_job()
        self.assertTrue(self.vm.pause(job_id))
        self.assertTrue((self.vm.task_detail(job_id) or {})["paused"])
        self.assertEqual(self.vm.active_tasks()[0]["status_tr"], "duraklatıldı")
        self.assertTrue(self.vm.resume(job_id))
        self.assertFalse((self.vm.task_detail(job_id) or {})["paused"])
        self.assertTrue(self.vm.cancel(job_id))
        self.assertFalse(self.vm.pause(job_id))

    def test_pause_is_refused_for_non_goal_jobs(self):
        job_id = self.runtime.store.create("other", "x", {}, 5, "default")
        self.runtime.store.set_status(job_id, "running")
        self.assertFalse(self.vm.pause(job_id))

    def test_recoverable_goals_are_listed(self):
        job_id = self.goal_job()
        self.runtime.store.mark_interrupted()
        self.assertEqual([t["id"] for t in self.vm.recoverable_tasks()], [job_id])


class ToolAndLogViewTests(Base):
    def test_active_tools_come_from_the_task_manager(self):
        from core.task_manager import TaskManager
        manager = TaskManager()
        running = manager.start("sys_info", {"query": "x"})
        done = manager.start("open_app", {})
        manager.finish(done)
        vm = HudViewModel(self.runtime, self.ui, agent_core=SimpleNamespace(task_manager=manager))
        rows = vm.active_tools()
        self.assertEqual([r["task_id"] for r in rows], [running])
        self.assertEqual(rows[0]["tool"], "sys_info")
        self.assertEqual(self.vm.active_tools(), [], "agent_core yoksa boş döner")

    def test_tool_history_reads_the_persistent_store(self):
        from core.task_manager import TaskManager
        manager = TaskManager(history=self.runtime.history)
        manager.finish(manager.start("sys_info", {}))
        manager.finish(manager.start("open_app", {}), status="failed", error="Hata: x")
        rows = self.vm.tool_history(limit=5)
        self.assertEqual({r["tool"] for r in rows}, {"sys_info", "open_app"})
        self.assertEqual(len(self.vm.tool_history(status="failed")), 1)

    def test_logs_are_filtered_bounded_and_redacted(self):
        for i in range(30):
            self.entries.append(("INFO", f"[00:00:{i:02d}] INFO: satır {i}"))
        self.entries.append(("ERROR", "[00:01:00] ERROR: bozuldu AIzaSECRET0123456789ABCDEF"))
        self.entries.append(("WARN", "[00:01:01] WARN: dikkat"))
        errors = self.vm.logs(levels=("ERROR", "WARN"))
        self.assertEqual(len(errors), 2)
        self.assertNotIn("AIzaSECRET", " ".join(errors))
        self.assertEqual(len(self.vm.logs(limit=5)), 5)
        self.assertEqual(self.vm.logs(limit=5)[-1], self.entries[-1][1], "en yeni satır sonda")

    def test_logs_without_a_ui_buffer_are_empty(self):
        vm = HudViewModel(self.runtime, SimpleNamespace(_jarvis_state="X", approval_meta={}))
        self.assertEqual(vm.logs(), [])


class ConnectionTests(Base):
    def test_connection_states(self):
        cases = {"LISTENING": "çevrimiçi", "SPEAKING": "çevrimiçi", "THINKING": "çevrimiçi",
                 "ERROR": "hata", "INITIALISING": "bağlanıyor", "PAUSED": "duraklatıldı"}
        for state, expected in cases.items():
            self.ui._jarvis_state = state
            self.assertEqual(self.vm.connection()["label"], expected, state)

    def test_unknown_state_is_reported_as_unknown(self):
        self.ui._jarvis_state = "???"
        self.assertEqual(self.vm.connection()["label"], "bilinmiyor")

    def test_status_includes_connection_and_resources(self):
        status = self.vm.status()
        self.assertIn("connection", status)
        self.assertIn("resources", status)


class AttachmentTests(Base):
    def test_existing_files_are_attached_and_missing_ones_rejected(self):
        good = Path(self.dir.name) / "a.txt"
        good.write_text("x", encoding="utf-8")
        accepted, rejected = self.vm.attach_files([str(good), str(good), "C:/yok/yok.txt",
                                                   self.dir.name])
        self.assertEqual(len(accepted), 1, "tekrar eklenmez")
        self.assertEqual(len(rejected), 2, "yok olan ve klasör reddedilir")
        self.assertEqual(len(self.vm.attachments), 1)

    def test_secret_like_files_are_refused(self):
        for name in (".env", ".env.local", "id_rsa", "cert.pem", "app.key", "store.pfx"):
            path = Path(self.dir.name) / name
            path.write_text("secret", encoding="utf-8")
            accepted, rejected = self.vm.attach_files([str(path)])
            self.assertEqual((accepted, len(rejected)), ([], 1), name)

    def test_attachment_count_is_capped(self):
        paths = []
        for i in range(15):
            p = Path(self.dir.name) / f"f{i}.txt"
            p.write_text("x", encoding="utf-8")
            paths.append(str(p))
        accepted, _ = self.vm.attach_files(paths)
        self.assertEqual(len(accepted), 10)

    def test_compose_command_adds_paths_only_and_clears(self):
        path = Path(self.dir.name) / "video.mp4"
        path.write_bytes(b"\x00\x01")
        self.vm.attach_files([str(path)])
        text = self.vm.compose_command("bunu kes")
        self.assertIn("bunu kes", text)
        self.assertIn(str(path), text)
        self.assertEqual(self.vm.attachments, [])
        self.assertEqual(self.vm.compose_command("sade"), "sade")

    def test_drop_path_parsing(self):
        self.assertEqual(parse_drop_paths("{C:/a b/c.txt} D:/x.txt"),
                         ["C:/a b/c.txt", "D:/x.txt"])
        self.assertEqual(parse_drop_paths('"C:/q r/s.png"'), ["C:/q r/s.png"])
        self.assertEqual(parse_drop_paths(""), [])
        self.assertEqual(parse_drop_paths("{unterminated"), ["unterminated"])


class ResourceSamplerTests(unittest.TestCase):
    READING = {"cpu": 12.0, "ram_percent": 40.0, "ram_used_gb": 6.4, "ram_total_gb": 16.0,
               "gpus": [{"name": "RTX", "util": 30.0, "mem_used": 2000.0, "mem_total": 8000.0}]}

    def test_before_the_first_sample_values_are_unknown(self):
        sampler = ResourceSampler(provider=lambda: self.READING)
        latest = sampler.latest()
        self.assertIsNone(latest["cpu"])
        self.assertIn("bilinmiyor", format_resources(latest))

    def test_sample_once_stores_and_formats(self):
        sampler = ResourceSampler(provider=lambda: self.READING)
        sampler.sample_once()
        text = format_resources(sampler.latest())
        for part in ("CPU %12", "RAM %40", "GPU", "VRAM 2000/8000"):
            self.assertIn(part, text)

    def test_missing_gpu_is_reported_not_invented(self):
        sampler = ResourceSampler(provider=lambda: dict(self.READING, gpus=[]))
        sampler.sample_once()
        self.assertIn("GPU yok/okunamadı", format_resources(sampler.latest()))

    def test_provider_failure_keeps_the_last_good_reading(self):
        calls = {"n": 0}

        def provider():
            calls["n"] += 1
            if calls["n"] > 1:
                raise RuntimeError("nvidia-smi çöktü")
            return self.READING

        sampler = ResourceSampler(provider=provider)
        sampler.sample_once()
        sampler.sample_once()
        self.assertEqual(sampler.latest()["cpu"], 12.0)
        self.assertTrue(sampler.latest()["stale"])

    def test_background_thread_samples_and_stops_cleanly(self):
        ticks = threading.Event()

        def provider():
            ticks.set()
            return self.READING

        sampler = ResourceSampler(provider=provider, interval_s=0.05)
        sampler.start()
        self.assertTrue(ticks.wait(2))
        sampler.start()  # idempotent
        sampler.stop()
        thread = sampler._thread
        self.assertTrue(thread is None or not thread.is_alive())

    def test_reading_the_latest_value_never_calls_the_provider(self):
        calls = []
        sampler = ResourceSampler(provider=lambda: calls.append(1) or self.READING)
        for _ in range(5):
            sampler.latest()
        self.assertEqual(calls, [])

    def test_slow_provider_does_not_block_readers(self):
        gate = threading.Event()

        def slow():
            gate.wait(3)
            return self.READING

        sampler = ResourceSampler(provider=slow, interval_s=0.01)
        sampler.start()
        started = time.monotonic()
        sampler.latest()
        self.assertLess(time.monotonic() - started, 0.5)
        gate.set()
        sampler.stop()


class TkSmokeV2(unittest.TestCase):
    def test_v2_panels_render_and_actions_work(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        root.withdraw()
        from hud.control_center import ControlCenter
        directory = tempfile.TemporaryDirectory()
        runtime = make_runtime(directory.name)
        sent = []
        try:
            ui = SimpleNamespace(_jarvis_state="LISTENING", approval_meta={}, _debug_entries=[
                ("ERROR", "[00:00:01] ERROR: örnek hata")])
            job_id = runtime.store.create("goal", "görev bir", {}, 5, "default")
            runtime.store.set_status(job_id, "running")
            queued = runtime.store.create("goal", "sıradaki", {}, 5, "default")
            vm = HudViewModel(runtime, ui)
            vm.resources = lambda: dict(ResourceSamplerTests.READING, stale=False)  # type: ignore[method-assign]
            center = ControlCenter(root, vm, on_command=sent.append, monitors_provider=lambda: [])
            center._refresh()
            for _ in range(3):
                root.update()
            self.assertTrue(any("sıradaki" in r for r in center.queue_box.get(0, "end")))
            self.assertIn("CPU %12", center.res_label.cget("text"))
            self.assertTrue(any("örnek hata" in r for r in center.log_box.get(0, "end")))
            center.task_box.selection_set(0)
            center._pause_selected()
            self.assertTrue((vm.task_detail(job_id) or {})["paused"])
            center._pause_selected()  # toggles back
            self.assertFalse((vm.task_detail(job_id) or {})["paused"])
            f = Path(directory.name) / "ek.txt"
            f.write_text("x", encoding="utf-8")
            center.attach([str(f)])
            center.entry.insert(0, "bunu işle")
            center._submit()
            self.assertIn(str(f), sent[0])
            self.assertEqual(vm.attachments, [])
            self.assertIsNotNone(queued)
            center.close()
        finally:
            runtime.close()
            root.destroy()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
