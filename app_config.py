# Alp Ünlü tarafından yapılmıştır — @alppunlu
from __future__ import annotations

import json
import os
from pathlib import Path

from core.secure_storage import load_secret, save_secret


BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"
CONFIG_PATH = CONFIG_DIR / "api_keys.json"
USER_CONFIG_DIR = Path(os.environ.get("APPDATA") or (Path.home() / ".jarvis")) / "JARVIS"
USER_CONFIG_PATH = USER_CONFIG_DIR / "config.json"

SECRET_KEYS = {"gemini_api_key", "youtube_api_key"}
SECRET_ENV_VARS = {
    "gemini_api_key": "JARVIS_GEMINI_API_KEY",
    "youtube_api_key": "JARVIS_YOUTUBE_API_KEY",
}


DEFAULT_CONFIG = {
    "gemini_api_key": "",
    "voice": "Charon",
    "youtube_api_key": "",
    "youtube_channel_handle": "",
}


def _read_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_user_config(config: dict) -> None:
    USER_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary = USER_CONFIG_PATH.with_suffix(USER_CONFIG_PATH.suffix + ".tmp")
    temporary.write_text(
        json.dumps(config, indent=4, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary.replace(USER_CONFIG_PATH)


def load_app_config() -> dict:
    config = dict(DEFAULT_CONFIG)
    # Project config is a public template. Secret fields are deliberately
    # ignored here so an accidentally committed key cannot be used.
    for key, value in _read_json(CONFIG_PATH).items():
        if key not in SECRET_KEYS:
            config[key] = value

    for key, value in _read_json(USER_CONFIG_PATH).items():
        if key not in SECRET_KEYS:
            config[key] = value

    for key, env_name in SECRET_ENV_VARS.items():
        env_value = os.environ.get(env_name, "").strip()
        config[key] = env_value or load_secret(key)
    return config


def save_app_config(updates: dict) -> dict:
    config = load_app_config()
    user_config = {
        key: value
        for key, value in _read_json(USER_CONFIG_PATH).items()
        if key not in SECRET_KEYS
    }
    for key, value in (updates or {}).items():
        if value is None:
            continue
        if key in SECRET_KEYS:
            save_secret(key, str(value))
            continue
        config[key] = value
        user_config[key] = value
    _write_user_config(user_config)
    return load_app_config()


def get_app_config_value(key: str, default=None):
    return load_app_config().get(key, default)


def has_gemini_api_key() -> bool:
    value = str(get_app_config_value("gemini_api_key", "") or "").strip()
    return bool(value)
