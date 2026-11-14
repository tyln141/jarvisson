"""Phase 4 remainder: preview privacy, monitor selection, workspace binding, HUD lifecycle.

Offline: fake monitors, fake screen grabber, temp directories. No real capture, no network.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.system.files import Workspace
from engines.system.monitors import Monitor
from hud.preview import PreviewController, describe_monitor
from hud.resources import ResourceSampler
from hud.viewmodel import HudViewModel
from tests.test_hud import make_runtime


def mon(index, primary, left, width=1920, height=1080):
    return Monitor(index, f"\\\\.\\DISPLAY{index}", primary, left, 0, width, height,
                   left, 0, width, height - 40, 1.0)


M1, M2 = mon(1, True, 0), mon(2, False, 1920)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class PreviewPrivacyTests(unittest.TestCase):
    def controller(self, monitors=None, grab=None, clock=None, max_on_s=300):
        self.grabbed = []
        monitors = [M1, M2] if monitors is None else monitors

        def default_grab(monitor):
            self.grabbed.append(monitor.index)
            return (4, 2), b"\x00" * 32

        return PreviewController(lambda: list(monitors), grab or default_grab,
                                 clock=clock or time.monotonic, max_on_s=max_on_s)

    def test_off_by_default_and_never_captures_until_enabled(self):
        preview = self.controller()
        self.assertFalse(preview.enabled)
        self.assertIsNone(preview.frame())
        self.assertEqual(self.grabbed, [])

    def test_enable_selects_the_requested_monitor_only(self):
        preview = self.controller()
        ok, _msg = preview.enable(2)
        self.assertTrue(ok)
        self.assertEqual(preview.frame(), ((4, 2), b"\x00" * 32))
        self.assertEqual(self.grabbed, [2])
        self.assertEqual(preview.monitor_index, 2)

    def test_enable_rejects_an_unknown_monitor_and_stays_off(self):
        preview = self.controller()
        ok, msg = preview.enable(7)
        self.assertFalse(ok)
        self.assertIn("monitör", msg.lower())
        self.assertFalse(preview.enabled)
        self.assertEqual(self.grabbed, [])

    def test_no_monitors_means_no_preview(self):
        preview = self.controller(monitors=[])
        self.assertFalse(preview.enable(1)[0])

    def test_disable_drops_frames_and_stops_capturing(self):
        preview = self.controller()
        preview.enable(1)
        preview.frame()
        preview.disable("kullanıcı")
        self.assertIsNone(preview.frame())
        self.assertEqual(self.grabbed, [1])
        self.assertEqual(preview.last_reason, "kullanıcı")

    def test_it_switches_itself_off_after_the_time_limit(self):
        clock = FakeClock()
        preview = self.controller(clock=clock, max_on_s=60)
        preview.enable(1)
        self.assertIsNotNone(preview.frame())
        clock.now += 61
        self.assertIsNone(preview.frame())
        self.assertFalse(preview.enabled)
        self.assertIn("zaman", preview.last_reason)

    def test_activity_extends_the_time_limit(self):
        clock = FakeClock()
        preview = self.controller(clock=clock, max_on_s=60)
        preview.enable(1)
        clock.now += 50
        preview.touch()
        clock.now += 50
        self.assertIsNotNone(preview.frame())

    def test_unplugged_monitor_turns_the_preview_off(self):
        monitors = [M1, M2]
        preview = self.controller(monitors=monitors)
        preview.enable(2)
        monitors.remove(M2)
        self.assertIsNone(preview.frame())
        self.assertFalse(preview.enabled)
        self.assertIn("monitör", preview.last_reason.lower())

    def test_grab_failure_turns_it_off_and_hides_the_raw_error(self):
        def boom(_monitor):
            raise OSError("C:/Users/gizli/yol erişilemedi")

        preview = self.controller(grab=boom)
        preview.enable(1)
        self.assertIsNone(preview.frame())
        self.assertFalse(preview.enabled)
        self.assertNotIn("gizli", preview.last_reason)
        self.assertIn("OSError", preview.last_reason)

    def test_a_preview_session_never_writes_files(self):
        before = set(os.listdir(tempfile.gettempdir()))
        with tempfile.TemporaryDirectory() as cwd:
            old = os.getcwd()
            os.chdir(cwd)
            try:
                preview = self.controller()
                preview.enable(1)
                for _ in range(3):
                    preview.frame()
                preview.disable("bitti")
                self.assertEqual(os.listdir(cwd), [])
            finally:
                os.chdir(old)
        created = set(os.listdir(tempfile.gettempdir())) - before
        self.assertFalse([n for n in created if n.lower().endswith((".png", ".jpg", ".bmp"))])

    def test_monitor_labels_are_descriptive(self):
        self.assertIn("birincil", describe_monitor(M1))
        self.assertIn("ikincil", describe_monitor(M2))
        self.assertIn("1920x1080", describe_monitor(M1))


class WorkspaceBindingTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.runtime = make_runtime(self.dir.name)
        self.addCleanup(self.runtime.close)
        self.roots: list[str] = []
        self.workspace = Workspace(lambda: list(self.roots), lambda r: self.roots.__setitem__(
            slice(None), r))
        self.ui = SimpleNamespace(_jarvis_state="LISTENING", approval_meta={})
        self.vm = HudViewModel(self.runtime, self.ui, self.workspace)
        # The guard refuses AppData (where the system temp dir lives), so the project
        # folder is created next to the tests and removed afterwards.
        self.projects_dir = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.projects_dir.cleanup)
        self.project = Path(self.projects_dir.name) / "projeA"
        self.project.mkdir()

    def test_connect_registers_the_folder_and_reports_it(self):
        ok, msg = self.vm.connect_workspace(str(self.project))
        self.assertTrue(ok, msg)
        self.assertEqual(len(self.vm.projects()["workspaces"]), 1)

    def test_forbidden_or_missing_folders_are_refused_with_a_reason(self):
        ok, msg = self.vm.connect_workspace(str(Path(self.dir.name) / "yok"))
        self.assertFalse(ok)
        self.assertTrue(msg)
        ok, _ = self.vm.connect_workspace("C:\\")
        self.assertFalse(ok, "sürücü kökü çalışma alanı olamaz")
        self.assertEqual(self.roots, [])

    def test_activate_only_a_connected_project_or_global(self):
        self.vm.connect_workspace(str(self.project))
        self.assertTrue(self.vm.activate_project("projeA"))
        self.assertEqual(self.runtime.state["active_project"], "projeA")
        self.assertFalse(self.vm.activate_project("baskaProje"))
        self.assertEqual(self.runtime.state["active_project"], "projeA")
        self.assertTrue(self.vm.activate_project("global"))
        self.assertEqual(self.runtime.state["active_project"], "global")

    def test_disconnecting_the_active_project_falls_back_to_global(self):
        self.vm.connect_workspace(str(self.project))
        self.vm.activate_project("projeA")
        self.assertTrue(self.vm.disconnect_workspace(str(self.project)))
        self.assertEqual(self.runtime.state["active_project"], "global")
        self.assertEqual(self.vm.projects()["workspaces"], [])

    def test_attachments_do_not_widen_the_workspace(self):
        outside = Path(self.dir.name) / "disarida.txt"
        outside.write_text("x", encoding="utf-8")
        self.vm.connect_workspace(str(self.project))
        accepted, _ = self.vm.attach_files([str(outside)])
        self.assertEqual(len(accepted), 1, "kullanıcının seçtiği dosya yol olarak eklenir")
        with self.assertRaises(ValueError):
            self.workspace.resolve(str(outside))

    def test_without_a_workspace_object_everything_is_refused_cleanly(self):
        vm = HudViewModel(self.runtime, self.ui)
        ok, msg = vm.connect_workspace(str(self.project))
        self.assertFalse(ok)
        self.assertTrue(msg)
        self.assertFalse(vm.disconnect_workspace("x"))


class TkIntegration(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            self.root = tk.Tk()
        except Exception as exc:
            self.skipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.runtime = make_runtime(self.dir.name)
        self.addCleanup(self.runtime.close)
        self.sent = []
        self.stopped = []
        self.ui = SimpleNamespace(_jarvis_state="LISTENING", approval_meta={}, _debug_entries=[])

    def center(self, monitors=(M1, M2), sampler=None, **kw):
        from hud.control_center import ControlCenter
        roots: list[str] = []
        workspace = Workspace(lambda: list(roots), lambda r: roots.__setitem__(slice(None), r))
        self.grabs = []

        def grab(monitor):
            self.grabs.append(monitor.index)
            return (2, 2), b"\x10\x20\x30\x00" * 4

        preview = PreviewController(lambda: list(monitors), grab)
        vm = HudViewModel(self.runtime, self.ui, workspace, sampler=sampler)
        self.vm, self.preview = vm, preview
        return ControlCenter(self.root, vm, on_command=self.sent.append,
                             on_stop=lambda: self.stopped.append(1),
                             monitors_provider=lambda: list(monitors), preview=preview, **kw)

    def test_preview_is_off_until_the_user_enables_it_and_off_again_on_toggle(self):
        center = self.center()
        center._refresh()
        self.assertFalse(self.preview.enabled)
        self.assertEqual(self.grabs, [])
        center._preview_on.set(True)
        center._toggle_preview()
        center._refresh()
        self.assertTrue(self.preview.enabled)
        self.assertTrue(self.grabs)
        center._preview_on.set(False)
        center._toggle_preview()
        count = len(self.grabs)
        center._refresh()
        self.assertEqual(len(self.grabs), count)
        self.assertFalse(self.preview.enabled)
        center.close()

    def test_monitor_choice_drives_the_captured_monitor(self):
        center = self.center()
        center._monitor_choice.set("2")
        center._preview_on.set(True)
        center._toggle_preview()
        center._refresh()
        self.assertEqual(set(self.grabs), {2})
        center.close()

    def test_move_window_to_the_chosen_monitor(self):
        center = self.center()
        center.move_to_monitor(2)
        self.root.update()
        self.assertTrue(center.win.geometry().split("+", 1)[1].startswith(str(1920 + 320)),
                        center.win.geometry())
        center.move_to_monitor(1)
        self.root.update()
        self.assertFalse(center.win.geometry().split("+", 1)[1].startswith(str(1920)))
        center.close()

    def test_a_failing_capture_switches_the_preview_off_visibly(self):
        center = self.center()

        def boom(_m):
            raise RuntimeError("secret path")

        self.preview._grab = boom  # type: ignore[attr-defined]
        center._preview_on.set(True)
        center._toggle_preview()
        center._refresh()
        self.assertFalse(center._preview_on.get())
        self.assertNotIn("secret", str(center.preview.cget("text")))
        center.close()

    def test_attach_then_submit_sends_paths_and_task_buttons_work_together(self):
        center = self.center()
        job_id = self.runtime.store.create("goal", "tümleşik", {}, 5, "default")
        self.runtime.store.set_status(job_id, "running")
        f = Path(self.dir.name) / "ek.txt"
        f.write_text("x", encoding="utf-8")
        center._refresh()
        center.attach([str(f)])
        center.task_box.selection_set(0)
        center._pause_selected()
        self.assertTrue(self.vm.task_detail(job_id)["paused"])  # type: ignore[index]
        center._pause_selected()
        self.assertFalse(self.vm.task_detail(job_id)["paused"])  # type: ignore[index]
        center.entry.insert(0, "işle")
        center._submit()
        self.assertIn(str(f), self.sent[0])
        center._cancel_selected()
        self.assertEqual((self.runtime.store.get(job_id) or {})["status"], "cancelled")
        center.close()

    def test_close_stops_sampler_preview_and_timers_and_is_idempotent(self):
        sampler = ResourceSampler(provider=lambda: {"cpu": 1.0, "ram_percent": 1.0,
                                                     "ram_used_gb": 1.0, "ram_total_gb": 2.0,
                                                     "gpus": []}, interval_s=0.02)
        sampler.start()
        own_thread = sampler._thread
        closed = []
        center = self.center(sampler=sampler, on_close=lambda: closed.append(1))
        center._preview_on.set(True)
        center._toggle_preview()
        center.close()
        center.close()
        self.assertEqual(closed, [1], "kapanış geri çağrısı bir kez çalışır")
        self.assertFalse(self.preview.enabled)
        self.assertTrue(sampler._thread is None or not sampler._thread.is_alive())
        self.assertIsNone(center._after)
        self.assertIsNone(center._anim_after)
        # Check THIS test's sampler thread, not the global thread list: another
        # test's sampler whose provider is still inside a slow call (stop() only
        # waits 1 s for such a daemon) also carries the name "hud-resources".
        assert own_thread is not None
        own_thread.join(2.0)
        self.assertFalse(own_thread.is_alive())

    def test_refresh_errors_never_escape_the_tick(self):
        center = self.center()
        self.vm.logs = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("log kaynağı bozuk"))  # type: ignore[method-assign]
        center._tick()  # must not raise
        self.assertIn("HUD yenileme hatası", center.status.cget("text"))
        center.close()


if __name__ == "__main__":
    unittest.main()
