"""Guarded git: allow-listed subcommands only, no push, no history rewriting,
no commits on protected branches, repo-supplied hooks disabled."""

from __future__ import annotations

import atexit
import os
import re
import shutil
import tempfile
import threading
from pathlib import Path

from actions.proc import ProcResult, run_cancellable

PROTECTED = {"main", "master", "production", "release", "develop"}
BRANCH_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,80}$")
READ_ONLY = {"status": ["status", "--short", "--branch"], "diff": ["diff", "--stat", "--patch", "--no-color"],
             "log": ["log", "--oneline", "-n", "15", "--no-color"], "branch": ["branch", "--show-current"]}


class GitGuardError(ValueError):
    pass


def _git() -> str:
    exe = shutil.which("git")
    if not exe:
        raise GitGuardError("git kurulu değil.")
    return exe


_EMPTY_HOOKS: str | None = None
_HOOKS_LOCK = threading.Lock()


def _hooks_dir() -> str:
    """Empty hooks dir: created lazily once per process, removed at interpreter exit."""
    global _EMPTY_HOOKS
    with _HOOKS_LOCK:
        if _EMPTY_HOOKS is None or not os.path.isdir(_EMPTY_HOOKS):
            _EMPTY_HOOKS = tempfile.mkdtemp(prefix="jarvis-nohooks-")
            atexit.register(shutil.rmtree, _EMPTY_HOOKS, True)
        return _EMPTY_HOOKS


def _run(repo: Path, *args: str, timeout: float = 60) -> ProcResult:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    argv = [_git(), "-c", f"core.hooksPath={_hooks_dir()}", "-c", "core.fsmonitor=false",
            "-c", "protocol.ext.allow=never", "-C", str(repo), *args]
    return run_cancellable(argv, timeout=timeout, env=env)


def _require_repo(repo: Path) -> None:
    if not (repo / ".git").exists():
        raise GitGuardError("Bu klasör bir git deposu değil.")


def current_branch(repo: Path) -> str:
    result = _run(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if result.returncode != 0:
        raise GitGuardError("Dal okunamadı.")
    return result.stdout.strip()


def read(repo: Path, what: str) -> str:
    _require_repo(repo)
    if what not in READ_ONLY:
        raise GitGuardError(f"Desteklenmeyen okuma: {what}")
    result = _run(repo, *READ_ONLY[what])
    text = (result.stdout or result.stderr).strip()
    return text[:8000] if result.returncode == 0 else f"git hatası: {text[:500]}"


def create_branch(repo: Path, name: str) -> str:
    _require_repo(repo)
    if not BRANCH_OK.match(name) or ".." in name or name.endswith((".lock", "/")) or name.lower() in PROTECTED:
        raise GitGuardError("Geçersiz veya korumalı dal adı.")
    result = _run(repo, "switch", "-c", name)
    return f"Dal oluşturuldu ve geçildi: {name}" if result.returncode == 0 else f"git hatası: {result.stderr.strip()[:300]}"


def commit(repo: Path, message: str, paths: list[str] | None = None) -> str:
    _require_repo(repo)
    branch = current_branch(repo)
    if branch.lower() in PROTECTED or branch == "HEAD":
        raise GitGuardError(f"'{branch}' korumalı/ayrık; önce git_branch ile yeni dal açın. Commit yapılmadı.")
    message = (message or "").strip()
    if not message or message.startswith("-"):
        raise GitGuardError("Geçersiz commit mesajı.")
    if paths:
        for p in paths:
            if p.startswith("-") or ".." in Path(p).parts or Path(p).is_absolute():
                raise GitGuardError(f"Geçersiz yol: {p}")
        staged = _run(repo, "add", "--", *paths)
    else:
        staged = _run(repo, "add", "-u")  # tracked files only; never sweeps in untracked secrets
    if staged.returncode != 0:
        return f"git add hatası: {staged.stderr.strip()[:300]}"
    result = _run(repo, "commit", "-m", message[:300])
    return result.stdout.strip()[:500] if result.returncode == 0 else f"git hatası: {(result.stdout + result.stderr).strip()[:300]}"
