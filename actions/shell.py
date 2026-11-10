"""Restricted Windows command runner.

The assistant never invokes a command shell. Only a small read-only
diagnostic allowlist is accepted. The executable is resolved *only* inside
``%SystemRoot%\\System32`` and run by absolute path, so neither a path-based
bypass (``C:\\temp\\ping.exe``) nor a planted file in the working directory can
satisfy the allowlist. Separators/redirection are rejected before
``subprocess.run`` is reached.
"""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path


# Defense in depth: token-exact names that must never run (the allowlist is
# the real gate). Token matching avoids substring false positives ("rd" in
# a hostname).
BLOCKED = {
    "format", "del", "erase", "rmdir", "rd", "shutdown", "net", "reg",
    "bcdedit", "diskpart", "powershell", "pwsh", "cmd",
}

SAFE_EXECUTABLES = {
    "getmac",
    "hostname",
    "ipconfig",
    "netstat",
    "nslookup",
    "ping",
    "systeminfo",
    "tasklist",
    "tracert",
    "where",
    "whoami",
}

# Arguments that change state, hit remote machines, or never terminate.
DENIED_ARGS = {
    "ipconfig": {"/release", "/release6", "/renew", "/renew6", "/flushdns",
                 "/registerdns", "/setclassid", "/setclassid6"},
    "ping": {"-t", "/t"},
    "tasklist": {"/s", "/u", "/p"},
    "systeminfo": {"/s", "/u", "/p"},
    "getmac": {"/s", "/u", "/p"},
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


def _system32_dir() -> Path | None:
    if os.name != "nt":
        return None
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
    return Path(root) / "System32" if root else None


def _resolve_system_executable(name: str) -> Path | None:
    system32 = _system32_dir()
    if system32 is None:
        return None
    candidate = system32 / f"{name}.exe"
    return candidate if candidate.is_file() else None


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

    for marker in CONTROL_MARKERS:
        if marker in raw:
            return "Güvenlik: Komut zinciri, yönlendirme veya kabuk ifadesi engellendi."

    try:
        tokens = _tokenize(raw)
    except ValueError as exc:
        return f"Güvenlik: {exc}"
    if not tokens:
        return "Komut belirtilmedi."

    for token in tokens:
        normalized = _executable_name(token)
        if normalized in BLOCKED:
            return f"Güvenlik: Bu komut engellendi → {normalized}"

    first = tokens[0]
    if any(separator in first for separator in ("\\", "/", ":")):
        return "Güvenlik: Yürütülebilir dosya yolu belirtilemez; yalnızca komut adı kullanılabilir. (engellendi)"

    executable = _executable_name(first)
    if executable not in SAFE_EXECUTABLES:
        return f"Güvenlik: Komut allowlist içinde değil → {executable}"

    denied = DENIED_ARGS.get(executable, set())
    for argument in tokens[1:]:
        if argument.lower() in denied:
            return f"Güvenlik: Bu argüman engellendi → {argument}"

    resolved = _resolve_system_executable(executable)
    if resolved is None:
        return f"Güvenlik: '{executable}' System32 içinde bulunamadı veya bu platformda desteklenmiyor."

    timeout_seconds = max(1, min(int(timeout), 120))
    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": timeout_seconds,
        "encoding": "utf-8",
        "errors": "replace",
        "shell": False,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    # capture_output sets stdout/stderr itself; stdin must not conflict.
    try:
        result = subprocess.run([str(resolved), *tokens[1:]], **kwargs)
        return _format_output(result.stdout, result.stderr)
    except subprocess.TimeoutExpired:
        return f"Komut zaman aşımına uğradı ({timeout_seconds}s)."
    except (OSError, ValueError) as exc:
        return f"Hata: {type(exc).__name__}: {exc}"
