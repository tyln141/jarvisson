import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_config
from actions.shell import shell_run
from core.secure_storage import load_secret, save_secret


class SecurityFoundationTests(unittest.TestCase):
    def test_project_config_cannot_supply_a_secret(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            project_config = root / "api_keys.json"
            user_config = root / "user.json"
            project_config.write_text(
                '{"gemini_api_key": "DONT_USE", "voice": "Charon"}',
                encoding="utf-8",
            )
            with patch.object(app_config, "CONFIG_PATH", project_config), \
                    patch.object(app_config, "USER_CONFIG_PATH", user_config), \
                    patch.object(app_config, "USER_CONFIG_DIR", root), \
                    patch.object(app_config, "load_secret", return_value=""), \
                    patch.dict(os.environ, {"JARVIS_GEMINI_API_KEY": ""}, clear=False):
                self.assertFalse(app_config.has_gemini_api_key())

    def test_environment_secret_is_supported(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            with patch.object(app_config, "CONFIG_PATH", root / "missing.json"), \
                    patch.object(app_config, "USER_CONFIG_PATH", root / "user.json"), \
                    patch.object(app_config, "load_secret", return_value=""), \
                    patch.dict(os.environ, {"JARVIS_GEMINI_API_KEY": "test-secret"}, clear=False):
                self.assertEqual(app_config.get_app_config_value("gemini_api_key"), "test-secret")

    def test_youtube_environment_secret_is_supported(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            with patch.object(app_config, "CONFIG_PATH", root / "missing.json"), \
                    patch.object(app_config, "USER_CONFIG_PATH", root / "user.json"), \
                    patch.object(app_config, "load_secret", return_value=""), \
                    patch.dict(os.environ, {"JARVIS_YOUTUBE_API_KEY": "youtube-test-secret"}, clear=False):
                self.assertEqual(
                    app_config.get_app_config_value("youtube_api_key"),
                    "youtube-test-secret",
                )

    def test_youtube_key_is_saved_as_secret_and_handle_as_public_config(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            user_config = root / "user.json"
            with patch.object(app_config, "CONFIG_PATH", root / "missing.json"), \
                    patch.object(app_config, "USER_CONFIG_PATH", user_config), \
                    patch.object(app_config, "USER_CONFIG_DIR", root), \
                    patch.object(app_config, "load_secret", return_value=""), \
                    patch.object(app_config, "save_secret") as save_secret:
                app_config.save_app_config(
                    {
                        "youtube_api_key": "youtube-test-secret",
                        "youtube_channel_handle": "@jarvis-test",
                    }
                )

            save_secret.assert_called_once_with("youtube_api_key", "youtube-test-secret")
            stored = json.loads(user_config.read_text(encoding="utf-8"))
            self.assertEqual(stored["youtube_channel_handle"], "@jarvis-test")
            self.assertNotIn("youtube_api_key", stored)

    def test_dpapi_round_trip_does_not_write_plaintext(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            path = Path(directory) / "secrets.json"
            save_secret("gemini_api_key", "test-secret", path=path)
            self.assertNotIn("test-secret", path.read_text(encoding="utf-8"))
            self.assertEqual(load_secret("gemini_api_key", path=path), "test-secret")

    def test_user_config_scrubs_legacy_plaintext_secret_fields(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as directory:
            root = Path(directory)
            user_config = root / "user.json"
            user_config.write_text(
                '{"gemini_api_key": "legacy", "voice": "Charon"}',
                encoding="utf-8",
            )
            with patch.object(app_config, "CONFIG_PATH", root / "missing.json"), \
                    patch.object(app_config, "USER_CONFIG_PATH", user_config), \
                    patch.object(app_config, "USER_CONFIG_DIR", root), \
                    patch.object(app_config, "load_secret", return_value=""), \
                    patch.object(app_config, "save_secret") as save_secret:
                app_config.save_app_config({"voice": "Kore"})
            self.assertNotIn("gemini_api_key", user_config.read_text(encoding="utf-8"))
            save_secret.assert_not_called()

    def test_shell_rejects_shell_chaining_and_shell_hosts(self):
        self.assertIn("engellendi", shell_run("whoami & whoami").lower())
        self.assertIn("engellendi", shell_run("powershell -Command Get-Date").lower())
        self.assertIn("allowlist", shell_run("echo hello").lower())


if __name__ == "__main__":
    unittest.main()
