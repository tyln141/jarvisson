"""Developer tools. All paths are confined to registered workspaces; nothing touches
JARVIS's own source unless the ``dev_self_modify`` flag is set in the environment."""

from __future__ import annotations

import re
from pathlib import Path

from core.dynamic_tools import ToolDef, object_schema
from engines.dev import debug_loop, gitguard, patching, runner
from engines.dev.mission import DevMission, MissionError
from engines.system.files import FileGuardError

STR = {"type": "STRING"}
INT = {"type": "INTEGER"}
BOOL = {"type": "BOOLEAN"}
ARR = {"type": "ARRAY", "items": {"type": "STRING"}}


def _ws():
    from tools import system_tools
    return system_tools.workspace()


def _repo(path: str = ".") -> Path:
    target = _ws().resolve(path)
    return target if target.is_dir() else target.parent


def _applier() -> patching.PatchApplier:
    from core.jobs import default_data_dir
    return patching.PatchApplier(_ws(), default_data_dir() / "dev_backups")


def _safe(fn):
    def wrapper(args: dict) -> str:
        try:
            return fn(args)
        except (patching.PatchError, gitguard.GitGuardError, runner.RunnerError, FileGuardError, MissionError, ValueError) as exc:
            return f"Hata: {exc}"
        except OSError as exc:
            return f"Hata: {exc.strerror or exc}"
    return wrapper


@_safe
def dev_patch(args: dict) -> str:
    lines = _applier().apply(str(args.get("patch", "")), dry_run=bool(args.get("dry_run", False)))
    return ("Kuru çalıştırma — uygulanabilir:\n" if args.get("dry_run") else "Yama uygulandı:\n") + "\n".join(lines)


@_safe
def dev_patch_undo(args: dict) -> str:
    return _applier().undo_last()


@_safe
def git_info(args: dict) -> str:
    return gitguard.read(_repo(str(args.get("path", "."))), str(args.get("what", "status")))


@_safe
def git_branch(args: dict) -> str:
    return gitguard.create_branch(_repo(str(args.get("path", "."))), str(args.get("name", "")))


@_safe
def git_commit(args: dict) -> str:
    return gitguard.commit(_repo(str(args.get("path", "."))), str(args.get("message", "")), list(args.get("paths") or []) or None)


@_safe
def dev_run(args: dict) -> str:
    result = runner.run(str(args.get("command", "")), _repo(str(args.get("path", "."))), float(args.get("timeout", 120)))
    return runner.summarize(result)


def _referenced_files(output: str, root: Path, limit: int = 3) -> str:
    chunks, seen = [], set()
    for match in re.finditer(r'File "([^"]+)"', output):
        try:
            path = Path(_ws().resolve(match.group(1)))
        except FileGuardError:
            continue
        if path in seen or not path.is_file() or _ws().is_credential_file(path):
            continue
        seen.add(path)
        chunks.append(f"### {path.relative_to(root) if path.is_relative_to(root) else path}\n{path.read_text(encoding='utf-8', errors='replace')[:6000]}")
        if len(chunks) >= limit:
            break
    return "\n\n".join(chunks)


@_safe
def dev_debug_loop(args: dict) -> str:
    """Run tests, ask the model for a unified diff, apply it (guarded), repeat — bounded."""
    from core import runtime as rt
    from core.cancel import current_cancel_event
    root = _repo(str(args.get("path", ".")))
    command = str(args.get("command", "python -m unittest"))
    runner.build_argv(command)  # fail fast on a disallowed command
    runtime, applier, event = rt.get(), _applier(), current_cancel_event()

    def propose(output: str) -> str:
        prompt = ("Aşağıdaki test çıktısındaki hatayı düzelt. YALNIZCA geçerli bir unified diff döndür "
                  "(--- a/yol, +++ b/yol, @@ hunk'ları; yollar proje köküne göreli). Açıklama yazma.\n\n"
                  f"TEST ÇIKTISI:\n{output}\n\nİLGİLİ DOSYALAR:\n{_referenced_files(output, root)}")
        text = runtime.llm.generate("debug", prompt)
        text = text if isinstance(text, str) else str(getattr(text, "text", text))
        fence = re.search(r"```(?:diff)?\n(.*?)```", text, re.S)
        return (fence.group(1) if fence else text).strip()

    report = debug_loop.run_loop(
        lambda: runner.run(command, root, float(args.get("timeout", 180))), propose, applier.apply,
        max_iterations=int(args.get("max_iterations", 3)), cancelled=lambda: bool(event and event.is_set()))
    return report.text() + ("\nHer yama dev_patch_undo ile geri alınabilir." if report.patches_applied else "")


_MISSION: DevMission | None = None


def _mission() -> DevMission:
    """One process-wide mission store; the applier follows the current workspace."""
    global _MISSION
    mission = _MISSION
    if mission is None:
        mission = _MISSION = DevMission(_applier(), lambda: runner.run("python -m unittest", Path(".")))
    mission.applier = _applier()
    return mission


@_safe
def dev_mission_propose(args: dict) -> str:
    draft = _mission().propose(str(args.get("goal", "")), list(args.get("scope") or []), str(args.get("patch", "")))
    return (draft.preview() + "\n\n" + draft.patch.strip()
            + f"\n\nUygulamak için kullanıcı onayıyla dev_mission_apply(mission_id={draft.mission_id}, "
              f"patch_hash={draft.patch_hash}) çağrılır; hiçbir dosya henüz değişmedi.")


@_safe
def dev_mission_apply(args: dict) -> str:
    from core.cancel import current_cancel_event
    mission = _mission()
    root = _repo(str(args.get("path", ".")))
    command = str(args.get("command", "python -m unittest"))
    runner.build_argv(command)  # fail fast on a disallowed command
    timeout = float(args.get("timeout", 180))
    event = current_cancel_event()
    mission.run_tests = lambda: runner.run(command, root, timeout)
    mission.cancelled = lambda: bool(event and event.is_set())
    report = mission.apply(str(args.get("mission_id", "")), str(args.get("patch_hash", "")),
                           rollback_on_fail=args.get("rollback_on_fail", True) is not False)
    return report.text()


TOOLS = [
    ToolDef("dev_patch", "Çalışma alanındaki dosyalara unified diff uygular (hepsi-ya-hiç, yedekli, geri alınabilir). "
            "JARVIS'in kendi kaynağı varsayılan olarak yamalanamaz. dry_run=true yalnızca doğrular.",
            object_schema({"patch": STR, "dry_run": BOOL}, ["patch"]), dev_patch, risk="high"),
    ToolDef("dev_patch_undo", "Son uygulanan yamayı yedekten geri alır.", object_schema(), dev_patch_undo, risk="write"),
    ToolDef("git_info", "Git deposunu okur: what = status | diff | log | branch.",
            object_schema({"what": STR, "path": STR}), git_info, risk="read", taints=True),
    ToolDef("git_branch", "Yeni (korumasız) bir git dalı açar ve ona geçer.",
            object_schema({"name": STR, "path": STR}, ["name"]), git_branch, risk="write"),
    ToolDef("git_commit", "Değişiklikleri commit'ler. main/master/production dallarında reddedilir; push yoktur.",
            object_schema({"message": STR, "paths": ARR, "path": STR}, ["message"]), git_commit, risk="high"),
    ToolDef("dev_run", "Çalışma alanında izinli bir test/derleme komutu çalıştırır (python -m unittest|pytest, npm test, dotnet test…).",
            object_schema({"command": STR, "path": STR, "timeout": INT}, ["command"]), dev_run, risk="high", timeout_s=900, taints=True),
    ToolDef("dev_debug_loop", "Sınırlı (en çok 5) test→düzelt→tekrar döngüsü; yamalar korumalı uygulanır ve geri alınabilir.",
            object_schema({"command": STR, "path": STR, "max_iterations": INT, "timeout": INT}), dev_debug_loop,
            risk="high", timeout_s=1800, taints=True),
    ToolDef("dev_mission_propose",
            "Test-güdümlü geliştirme görevi taslağı: hedef + kapsam (değiştirilebilecek dosyalar) + unified diff. "
            "Yamayı kuru çalıştırmayla doğrular, DOSYA DEĞİŞTİRMEZ; diff önizlemesi ve sha256 özeti döndürür.",
            object_schema({"goal": STR, "scope": ARR, "patch": STR}, ["goal", "scope", "patch"]),
            dev_mission_propose, risk="read"),
    ToolDef("dev_mission_apply",
            "Onaylı görev taslağını uygular: önce baseline test, yama, sonra test; başarısızsa yamayı geri alır. "
            "mission_id ve patch_hash dev_mission_propose çıktısından gelir (özet uyuşmazsa hiçbir şey uygulanmaz).",
            object_schema({"mission_id": STR, "patch_hash": STR, "command": STR, "path": STR,
                           "rollback_on_fail": BOOL, "timeout": INT}, ["mission_id", "patch_hash"]),
            dev_mission_apply, risk="high", timeout_s=1800, taints=True),
]
