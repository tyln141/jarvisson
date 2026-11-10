"""Allow-listed command runner for builds/tests inside a workspace.

HONEST LIMIT: this is an allow-list plus a scrubbed environment, a timeout and
real cancellation — not an OS sandbox.  Test code still runs with the user's
privileges, which is why the tools built on it are ``high`` risk (HUD approval).
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from actions.proc import ProcResult, run_cancellable

MAX_OUTPUT = 12_000
PY_MODULES = {"unittest", "pytest", "compileall", "py_compile", "flake8", "ruff", "mypy"}
NPM_SCRIPTS = {"test", "lint", "build"}
CONTROL = re.compile(r"[&|;<>`\r\n]|\$\(")
SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|COOKIE|AUTH)", re.I)


class RunnerError(ValueError):
    pass


def scrubbed_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not SECRET_ENV.search(k) and not k.upper().startswith("JARVIS_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["CI"] = "1"
    return env


def build_argv(command: str) -> list[str]:
    if CONTROL.search(command or ""):
        raise RunnerError("Kabuk denetim karakterleri yasak.")
    try:
        parts = shlex.split(command, posix=False)
    except ValueError as exc:
        raise RunnerError(f"Komut çözümlenemedi: {exc}") from exc
    parts = [p.strip('"') for p in parts]
    if not parts:
        raise RunnerError("Komut boş.")
    head = parts[0].lower().removesuffix(".exe")
    if head in ("python", "py", "python3"):
        if len(parts) < 3 or parts[1] != "-m" or parts[2] not in PY_MODULES:
            raise RunnerError(f"İzinli: python -m {{{', '.join(sorted(PY_MODULES))}}}")
        return [sys.executable, *parts[1:]]
    if head == "npm":
        ok = (len(parts) >= 2 and parts[1] in {"test"}) or (len(parts) >= 3 and parts[1] == "run" and parts[2] in NPM_SCRIPTS)
        if not ok or any(p.startswith("--") and p.split("=")[0] in {"--prefix", "--userconfig", "--globalconfig"} for p in parts):
            raise RunnerError("İzinli: npm test, npm run test|lint|build")
        exe = shutil.which("npm.cmd") or shutil.which("npm")
    elif head == "dotnet" and len(parts) >= 2 and parts[1] in {"test", "build"}:
        exe = shutil.which("dotnet")
    elif head == "cargo" and len(parts) >= 2 and parts[1] in {"test", "check", "build"}:
        exe = shutil.which("cargo")
    elif head == "go" and len(parts) >= 2 and parts[1] in {"test", "vet", "build"}:
        exe = shutil.which("go")
    else:
        raise RunnerError("Bu komut izinli listede değil (python -m …, npm, dotnet, cargo, go).")
    if not exe:
        raise RunnerError(f"'{head}' kurulu değil.")
    return [exe, *parts[1:]]


def run(command: str, cwd: Path, timeout: float = 120) -> ProcResult:
    argv = build_argv(command)
    result = run_cancellable(argv, timeout=max(5, min(float(timeout), 900)), cwd=str(cwd), env=scrubbed_env())
    result.stdout, result.stderr = result.stdout[-MAX_OUTPUT:], result.stderr[-MAX_OUTPUT:]
    return result


def summarize(result: ProcResult) -> str:
    if result.cancelled:
        return "İPTAL EDİLDİ"
    if result.timed_out:
        return "ZAMAN AŞIMI"
    body = (result.stdout + "\n" + result.stderr).strip()
    return f"çıkış kodu {result.returncode}\n{body[-4000:]}"
