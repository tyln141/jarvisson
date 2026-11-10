"""Windows DPAPI-backed storage for local JARVIS secrets.

Secrets are encrypted for the current Windows user and kept outside the
project tree. Environment variables remain the preferred override for
automation and one-off runs.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path


class SecretStorageError(RuntimeError):
    """Raised when the platform cannot protect or read a secret."""


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _storage_path() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / ".jarvis"
    return base / "JARVIS" / "secrets.json"


def _dpapi_transform(value: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise SecretStorageError("Windows DPAPI kullanılamıyor.")

    try:
        crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
        kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
    except OSError as exc:
        raise SecretStorageError("Windows DPAPI yüklenemedi.") from exc

    input_buffer = ctypes.create_string_buffer(value)
    input_blob = _DataBlob(
        len(value), ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_char))
    )
    output_blob = _DataBlob()

    operation = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    operation.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    operation.restype = wintypes.BOOL

    ok = operation(
        ctypes.byref(input_blob),
        "JARVIS",
        None,
        None,
        None,
        0,
        ctypes.byref(output_blob),
    )
    if not ok:
        error = ctypes.get_last_error()
        raise SecretStorageError(f"Windows DPAPI işlemi başarısız oldu ({error}).")

    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)


def _read_store(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_store(path: Path, store: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(store, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary.replace(path)


def load_secret(name: str, *, path: Path | None = None) -> str:
    """Return one decrypted secret, or an empty string when absent."""

    stored = _read_store(path or _storage_path()).get(name)
    if not isinstance(stored, str) or not stored.startswith("dpapi:"):
        return ""
    try:
        encrypted = base64.b64decode(stored[6:].encode("ascii"), validate=True)
        return _dpapi_transform(encrypted, protect=False).decode("utf-8")
    except (ValueError, UnicodeError, SecretStorageError, OSError):
        return ""


def save_secret(name: str, value: str, *, path: Path | None = None) -> None:
    """Encrypt and save one secret outside the project tree."""

    destination = path or _storage_path()
    store = _read_store(destination)
    cleaned = str(value or "").strip()
    if cleaned:
        encrypted = _dpapi_transform(cleaned.encode("utf-8"), protect=True)
        store[name] = "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    else:
        store.pop(name, None)
    _write_store(destination, store)
