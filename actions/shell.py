"""Restricted Windows command runner.

The assistant never invokes a command shell. Only a small read-only command
allowlist is accepted, and command separators/redirection are rejected before
``subprocess.run`` is reached.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path


BLOCKED = [
    "format",
    "del",
    "erase",
    "rmdir",
    "rd",
    "shutdown",
    "net user",
    "reg",
    "bcdedit",
    "diskpart",
    "powershell",
    "pwsh",
    "cmd",
]

SAFE_EXECUTABLES = {
    "getmac",
    "hostname",
    "ipconfig",
    "netstat",
    "nslookup",
    "ping",
    "route",
    "systeminfo",
    "tasklist",
    "tracert",
    "ver",
    "where",
    "whoami",
}
CONTROL_MARKERS = ("&", "|", ";", ">", "<", "`", "$(", "\r", "\n")


def _tokenize(command: str) -> list[str]:
    try:
        tokens = shlex.split(command, posix=False)
    except ValueError as exc:
        raise ValueError("Komut sözdizimi geçersiz.") from exc
    cleaned = []
    for token in tokens:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
            token = token[1:-1]
        cleaned.append(token)
    return cleaned


def _executable_name(token: str) -> str:
    name = Path(token).name.lower()
    for suffix in (".exe", ".com", ".bat", ".cmd"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name


def _format_output(stdout: str, stderr: str) -> str:
    output = (stdout + stderr).strip()
    if not output:
        return "Komut başarıyla çalıştı (çıktı yok)."
    if len(output) > 800:
        output = output[:800] + "\n... (çıktı kısaltıldı)"
    return output


def shell_run(command: str, timeout: int = 30) -> str:
    raw = str(command or "").strip()
    if not raw:
        return "Komut belirtilmedi."

    lowered = raw.lower()
    for marker in CONTROL_MARKERS:
        if marker in raw:
            return "Güvenlik: Komut zinciri, yönlendirme veya kabuk ifadesi engellendi."
    for blocked in BLOCKED:
        if blocked in lowered:
            return f"Güvenlik: Bu komut engellendi → {blocked}"

    try:
        tokens = _tokenize(raw)
    except ValueError as exc:
        return f"Güvenlik: {exc}"
    if not tokens:
        return "Komut belirtilmedi."

    executable = _executable_name(tokens[0])
    if executable not in SAFE_EXECUTABLES:
        return f"Güvenlik: Komut allowlist içinde değil → {executable}"

    timeout_seconds = max(1, min(int(timeout), 120))
    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": timeout_seconds,
        "encoding": "utf-8",
        "errors": "replace",
        "shell": False,
    }
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    try:
        result = subprocess.run(tokens, **kwargs)
        return _format_output(result.stdout, result.stderr)
    except subprocess.TimeoutExpired:
        return f"Komut zaman aşımına uğradı ({timeout_seconds}s)."
    except (OSError, ValueError) as exc:
        return f"Hata: {type(exc).__name__}: {exc}"
