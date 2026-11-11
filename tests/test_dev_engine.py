import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions.proc import ProcResult
from engines.dev import debug_loop, gitguard, patching, runner
from engines.system.files import Workspace

DIFF = """--- a/calc.py
+++ b/calc.py
@@ -1,3 +1,3 @@
 def add(a, b):
-    return a - b
+    return a + b

"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "proj"
        self.root.mkdir()
        (self.root / "calc.py").write_text("def add(a, b):\n    return a - b\n\n", encoding="utf-8")
        self.store = [str(self.root)]
        self.ws = Workspace(lambda: list(self.store), lambda r: None, self.base / "j.jsonl")
        self.applier = patching.PatchApplier(self.ws, self.base / "bak")
        # these tests apply patches to temp projects that live inside the JARVIS tree
        p = patch.object(patching, "JARVIS_ROOT", self.base / "nonexistent-root")
        p.start()
        self.addCleanup(p.stop)


class PatchTests(Base):
    def test_apply_and_undo(self):
        self.applier.apply(DIFF)
        self.assertIn("a + b", (self.root / "calc.py").read_text())
        self.applier.undo_last()
        self.assertIn("a - b", (self.root / "calc.py").read_text())

    def test_dry_run_writes_nothing(self):
        self.applier.apply(DIFF, dry_run=True)
        self.assertIn("a - b", (self.root / "calc.py").read_text())

    def test_context_mismatch_is_all_or_nothing(self):
        (self.root / "other.py").write_text("x = 1\n")
        two = DIFF + "--- a/other.py\n+++ b/other.py\n@@ -1,1 +1,1 @@\n-x = 99\n+x = 2\n"
        with self.assertRaises(patching.PatchError):
            self.applier.apply(two)
        self.assertIn("a - b", (self.root / "calc.py").read_text())  # first file untouched too

    def test_new_file_and_crlf_preserved(self):
        (self.root / "w.txt").write_bytes(b"a\r\nb\r\n")
        self.applier.apply("--- a/w.txt\n+++ b/w.txt\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n")
        self.assertEqual((self.root / "w.txt").read_bytes(), b"a\r\nc\r\n")
        self.applier.apply("--- /dev/null\n+++ b/new.py\n@@ -0,0 +1,1 @@\n+print(1)\n")
        self.assertEqual((self.root / "new.py").read_text(), "print(1)\n")

    def test_escape_git_credentials_and_delete_refused(self):
        outside = self.base / "outside.txt"
        outside.write_text("x\n")
        (self.root / ".env").write_text("K=1\n")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("c\n")
        for target in ("../outside.txt", ".env", ".git/config"):
            with self.assertRaises(patching.PatchError, msg=target):
                self.applier.apply(f"--- a/{target}\n+++ b/{target}\n@@ -1,1 +1,1 @@\n-x\n+y\n")
        with self.assertRaises(patching.PatchError):
            self.applier.apply("--- a/calc.py\n+++ /dev/null\n@@ -1,1 +0,0 @@\n-def add\n")
        self.assertEqual(outside.read_text(), "x\n")

    def test_self_modification_refused_by_default(self):
        self.addCleanup(patch.stopall)
        patch.stopall()  # restore the real JARVIS_ROOT
        target = Path(patching.JARVIS_ROOT) / "tests" / "_selfmod_probe.txt"
        self.assertTrue(str(target).startswith(str(patching.JARVIS_ROOT)))
        ws = Workspace(lambda: [str(patching.JARVIS_ROOT)], lambda r: None)
        applier = patching.PatchApplier(ws, self.base / "bak2")
        with self.assertRaises(patching.PatchError) as ctx:
            applier.apply("--- a/core/prompt.txt\n+++ b/core/prompt.txt\n@@ -1,1 +1,1 @@\n-x\n+y\n")
        self.assertIn("kendi kaynak", str(ctx.exception))

    def test_malformed_and_oversized(self):
        for bad in ("", "not a diff", "--- a/x\n+++ b/x\n"):
            with self.assertRaises(patching.PatchError):
                patching.parse_patch(bad)
        with self.assertRaises(patching.PatchError):
            patching.parse_patch("x" * (patching.MAX_PATCH_BYTES + 1))


class RunnerTests(Base):
    def test_allowlist(self):
        for bad in ("rm -rf /", "powershell -c x", "python evil.py", "python -c print(1)", "python -m pip install x",
                    "python -m unittest && calc", "npm install", "npm run evil"):
            with self.assertRaises(runner.RunnerError, msg=bad):
                runner.build_argv(bad)
        self.assertEqual(runner.build_argv("python -m unittest -v")[0], sys.executable)

    def test_env_scrubbed(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "s", "JARVIS_X": "1", "MY_TOKEN": "t", "PATH_OK": "1"}):
            env = runner.scrubbed_env()
        self.assertNotIn("GEMINI_API_KEY", env)
        self.assertNotIn("JARVIS_X", env)
        self.assertNotIn("MY_TOKEN", env)
        self.assertIn("PATH_OK", env)

    def test_real_unittest_run_fail_then_pass(self):
        (self.root / "test_calc.py").write_text(
            "import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n"
            "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n", encoding="utf-8")
        failed = runner.run("python -m unittest", self.root, 60)
        self.assertNotEqual(failed.returncode, 0)
        self.applier.apply(DIFF)
        self.assertEqual(runner.run("python -m unittest", self.root, 60).returncode, 0)

    def test_timeout_reported(self):
        (self.root / "test_slow.py").write_text(
            "import time, unittest\nclass T(unittest.TestCase):\n    def test_s(self):\n        time.sleep(30)\n")
        result = runner.run("python -m unittest", self.root, 5)
        self.assertTrue(result.timed_out)
        self.assertEqual(runner.summarize(result), "ZAMAN AŞIMI")


class DebugLoopTests(Base):
    def fail(self, text="boom"):
        return ProcResult(1, "", text)

    def test_fixes_in_one_patch_with_real_files(self):
        (self.root / "test_calc.py").write_text(
            "import unittest\nfrom calc import add\nclass T(unittest.TestCase):\n"
            "    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n", encoding="utf-8")
        report = debug_loop.run_loop(lambda: runner.run("python -m unittest", self.root, 60), lambda out: DIFF,
                                     self.applier.apply, max_iterations=3)
        self.assertTrue(report.success, report.text())
        self.assertEqual((report.iterations, report.patches_applied), (2, 1))

    def test_stops_when_no_progress(self):
        report = debug_loop.run_loop(lambda: self.fail(), lambda out: "--- a/x\n+++ b/x\n", lambda p: ["ok"], max_iterations=5)
        self.assertEqual(report.reason, "aynı hata tekrarlandı (ilerleme yok)")
        self.assertEqual(report.iterations, 2)

    def test_hard_cap_and_empty_proposal_and_rejection_and_cancel(self):
        counter = iter(range(100))
        report = debug_loop.run_loop(lambda: self.fail(f"err {next(counter)}"), lambda out: "d", lambda p: ["x"], max_iterations=99)
        self.assertEqual(report.iterations, debug_loop.HARD_MAX_ITERATIONS)
        self.assertEqual(debug_loop.run_loop(lambda: self.fail(), lambda o: "", lambda p: [], max_iterations=3).reason,
                         "düzeltme önerisi üretilemedi")

        def reject(_p):
            raise patching.PatchError("kapsam dışı")
        self.assertIn("yama reddedildi", debug_loop.run_loop(lambda: self.fail(), lambda o: "d", reject).reason)
        self.assertEqual(debug_loop.run_loop(lambda: self.fail(), lambda o: "d", lambda p: [], cancelled=lambda: True).reason,
                         "iptal edildi")

    def test_timeout_stops_loop(self):
        report = debug_loop.run_loop(lambda: ProcResult(None, "", "", timed_out=True), lambda o: "d", lambda p: [])
        self.assertIn("zaman aşımı", report.reason)


@unittest.skipUnless(shutil.which("git"), "git not installed")
class GitGuardTests(Base):
    def setUp(self):
        super().setUp()
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"]):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, env=env)
        self.env = patch.dict(os.environ, {k: v for k, v in env.items() if k.startswith("GIT_")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cfg = subprocess.run(["git", "-C", str(self.root), "config", "user.name", "t"], capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.email", "t@t"], capture_output=True)

    def test_commit_on_main_refused_then_allowed_on_branch(self):
        (self.root / "calc.py").write_text("changed\n")
        with self.assertRaises(gitguard.GitGuardError):
            gitguard.commit(self.root, "x")
        self.assertIn("calc.py", gitguard.read(self.root, "status"))  # nothing was committed
        gitguard.create_branch(self.root, "jarvis/fix-add")
        self.assertEqual(gitguard.current_branch(self.root), "jarvis/fix-add")
        out = gitguard.commit(self.root, "fix add")
        self.assertIn("fix add", gitguard.read(self.root, "log"), out)

    def test_branch_name_validation_and_unsupported_reads(self):
        for bad in ("main", "--force", "a..b", "x.lock", "", "-d"):
            with self.assertRaises(gitguard.GitGuardError, msg=bad):
                gitguard.create_branch(self.root, bad)
        with self.assertRaises(gitguard.GitGuardError):
            gitguard.read(self.root, "push")
        with self.assertRaises(gitguard.GitGuardError):
            gitguard.read(self.base, "status")  # not a repo

    def test_commit_does_not_sweep_untracked_secrets(self):
        gitguard.create_branch(self.root, "jarvis/t")
        (self.root / ".env").write_text("SECRET=1\n")
        (self.root / "calc.py").write_text("changed\n")
        gitguard.commit(self.root, "only tracked")
        tracked = subprocess.run(["git", "-C", str(self.root), "ls-files"], capture_output=True, text=True).stdout
        self.assertNotIn(".env", tracked)

    def test_repo_hooks_do_not_run(self):
        gitguard.create_branch(self.root, "jarvis/h")
        hooks = self.root / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        marker = self.root / "hook_ran"
        (hooks / "pre-commit").write_text(f"#!/bin/sh\ntouch '{marker.as_posix()}'\n")
        (self.root / "calc.py").write_text("again\n")
        gitguard.commit(self.root, "hooks off")
        self.assertFalse(marker.exists())


class ToolRegistrationTests(unittest.TestCase):
    def test_risk_levels(self):
        from tools import dev_tools
        spec = {t.name: t for t in dev_tools.TOOLS}
        for name in ("dev_patch", "git_commit", "dev_run", "dev_debug_loop"):
            self.assertEqual(spec[name].risk, "high")
        self.assertEqual(spec["git_info"].risk, "read")
        self.assertTrue(spec["git_info"].taints and spec["dev_run"].taints)

    def test_tool_errors_are_returned_not_raised(self):
        from tools import dev_tools, system_tools
        ws = Workspace(lambda: [], lambda r: None)
        with patch.object(system_tools, "_default_workspace", lambda: ws):
            self.assertTrue(dev_tools.dev_run({"command": "python -m unittest"}).startswith("Hata"))
            self.assertTrue(dev_tools.dev_patch({"patch": DIFF}).startswith("Hata"))

    def test_nohooks_tempdir_is_removed_at_process_exit(self):
        root = Path(__file__).resolve().parents[1]
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "from engines.dev import gitguard; import os; "
                "print(gitguard._hooks_dir()); print(gitguard._hooks_dir())")
        r = subprocess.run([sys.executable, "-I", "-c", code, str(root)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        first, second = r.stdout.split()
        self.assertEqual(first, second, "süreç başına tek klasör")
        self.assertFalse(os.path.exists(first), "çıkışta temizlenmeli")

    def test_import_alone_creates_no_tempdir(self):
        root = Path(__file__).resolve().parents[1]
        code = ("import sys, tempfile, glob, os; sys.path.insert(0, sys.argv[1]); "
                "before = set(glob.glob(os.path.join(tempfile.gettempdir(), 'jarvis-nohooks-*'))); "
                "from engines.dev import gitguard; "
                "after = set(glob.glob(os.path.join(tempfile.gettempdir(), 'jarvis-nohooks-*'))); "
                "print(len(after - before))")
        r = subprocess.run([sys.executable, "-I", "-c", code, str(root)], capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "0", r.stderr)

    def test_self_modify_flag_defaults_off(self):
        from core import features
        self.assertFalse(features.is_enabled("dev_self_modify"))


if __name__ == "__main__":
    unittest.main()
