import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from actions import shell


class ShellHardeningTests(unittest.TestCase):
    def run_with_fake_system32(self, command, names=("ping", "hostname", "ipconfig")):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in names:
                (root / f"{name}.exe").write_bytes(b"")
            completed = SimpleNamespace(stdout="OK", stderr="", returncode=0)
            with patch.object(shell, "_system32_dir", return_value=root), \
                    patch.object(shell.subprocess, "run", return_value=completed) as run:
                result = shell.shell_run(command)
            return result, run, root

    def test_absolute_and_relative_paths_cannot_satisfy_allowlist(self):
        for command in (
            r"C:\Users\x\Downloads\ping.exe 127.0.0.1",
            r'"C:\temp\ping.exe" 127.0.0.1',
            r".\ping.exe",
            "../ping.exe",
            "D:ping.exe",
        ):
            with self.subTest(command=command):
                result, run, _ = self.run_with_fake_system32(command)
                self.assertIn("engellendi", result.lower())
                run.assert_not_called()

    def test_runs_the_system32_binary_by_absolute_path(self):
        result, run, root = self.run_with_fake_system32("ping 127.0.0.1")
        self.assertEqual(result, "OK")
        argv = run.call_args.args[0]
        self.assertEqual(Path(argv[0]), root / "ping.exe")
        self.assertEqual(argv[1:], ["127.0.0.1"])
        self.assertIs(run.call_args.kwargs["shell"], False)

    def test_planted_cwd_binary_is_never_used(self):
        # Nothing named ping.exe in "System32" -> refuse, do not fall back to PATH/cwd.
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(shell, "_system32_dir", return_value=Path(directory)), \
                    patch.object(shell.subprocess, "run") as run:
                result = shell.shell_run("ping 127.0.0.1")
        self.assertIn("System32", result)
        run.assert_not_called()

    def test_state_changing_and_removed_commands_are_rejected(self):
        for command in ("route print", "route add 1.2.3.4 mask 255.0.0.0 5.6.7.8", "ver", "echo hi"):
            with self.subTest(command=command):
                result, run, _ = self.run_with_fake_system32(command)
                self.assertIn("allowlist", result.lower())
                run.assert_not_called()

    def test_dangerous_arguments_are_rejected(self):
        for command in ("ipconfig /release", "ipconfig /FLUSHDNS", "ping -t 8.8.8.8", "tasklist /s remote"):
            with self.subTest(command=command):
                result, run, _ = self.run_with_fake_system32(command, names=("ping", "ipconfig", "tasklist"))
                self.assertIn("engellendi", result.lower())
                run.assert_not_called()

    def test_harmless_arguments_containing_short_blocked_words_still_work(self):
        # Old substring blocklist rejected anything containing "rd" / "reg" / "cmd".
        result, run, _ = self.run_with_fake_system32("ping yard.example.com")
        self.assertEqual(result, "OK")
        run.assert_called_once()

    def test_blocked_names_are_blocked_as_tokens(self):
        for command in ("powershell -c 1", "ping cmd", "whoami reg"):
            with self.subTest(command=command):
                result, run, _ = self.run_with_fake_system32(command, names=("ping", "whoami"))
                self.assertIn("engellendi", result.lower())
                run.assert_not_called()

    def test_control_markers_still_rejected(self):
        for command in ("whoami & whoami", "whoami | more", "ping 1 > x", "whoami; whoami", "whoami\nwhoami"):
            with self.subTest(command=command):
                self.assertIn("engellendi", shell.shell_run(command).lower())


if __name__ == "__main__":
    unittest.main()
