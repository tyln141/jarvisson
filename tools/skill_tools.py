"""Skill ecosystem tools: discover local skill folders, analyze them, install into quarantine.

None of these approves a skill: approval is a HUD-only decision that pins the content hash.
"""

from __future__ import annotations

from pathlib import Path

from core import runtime
from core.dynamic_tools import ToolDef, object_schema
from core.skill_install import SkillInstallError, analyze, discover, install

STR = {"type": "STRING"}
BOOL = {"type": "BOOLEAN"}


def _in_ws(path: str) -> str:
    from tools import system_tools
    return str(system_tools.workspace().resolve(path))


def _guarded(fn):
    def wrapper(args: dict) -> str:
        try:
            return fn(args)
        except (SkillInstallError, ValueError) as exc:  # FileGuardError is a ValueError
            return f"Hata: {exc}"
        except OSError as exc:
            return f"Hata: {exc.strerror or type(exc).__name__}"
    return wrapper


@_guarded
def skill_discover(args: dict) -> str:
    reports = discover([Path(_in_ws(str(args.get("path", "."))))], runtime.get().skills)
    if not reports:
        return "Bu klasörde skill adayı (manifest.json içeren alt klasör) bulunamadı."
    return "\n\n".join(("[KURULABİLİR] " if r.ok else "[KURULAMAZ] ") + r.render() for r in reports)


@_guarded
def skill_analyze(args: dict) -> str:
    return analyze(Path(_in_ws(str(args.get("path", "")))), runtime.get().skills).render()


@_guarded
def skill_install(args: dict) -> str:
    result = install(Path(_in_ws(str(args.get("path", "")))), runtime.get().skills,
                     replace=args.get("replace") is True)
    return result.message + (f" Eski sürüm yedeklendi: {result.backup}" if result.backup else "")


TOOLS = [
    ToolDef("skill_discover", "Çalışma alanındaki bir klasörde skill adaylarını bulur ve her biri için güvenlik "
            "analizi raporu üretir (hiçbir şey kurmaz).",
            object_schema({"path": STR}), skill_discover, risk="read", timeout_s=30, taints=True),
    ToolDef("skill_analyze", "Tek bir skill klasörünü statik olarak denetler: araçlar/riskler, boyut, tehlikeli "
            "kalıplar, dış bağlantılar.",
            object_schema({"path": STR}, ["path"]), skill_analyze, risk="read", timeout_s=30, taints=True),
    ToolDef("skill_install", "Skill klasörünü skills/ altına KARANTİNA olarak kopyalar (onaylamaz; model göremez). "
            "Aynı adlı skill varsa yalnızca replace=true ile ve yedekli güncellenir. Onay yalnızca HUD'dan verilir.",
            object_schema({"path": STR, "replace": BOOL}, ["path"]), skill_install, risk="high", timeout_s=60),
]
