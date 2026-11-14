"""Routine tools: the model may PROPOSE and LIST routines; approval is HUD-only."""

from __future__ import annotations

import json

from core import feature_status, routines
from core.dynamic_tools import ToolDef, object_schema

STR = {"type": "STRING"}
INT = {"type": "INTEGER"}


def _store() -> routines.RoutineStore:
    return routines.shared_store()


def _spec_of(name: str):
    from core import runtime
    try:
        return runtime.get().registry.get(name)
    except Exception:
        return None


def routine_propose(args: dict) -> str:
    try:
        raw = args.get("steps")
        if not isinstance(raw, list):
            return "Hata: steps bir liste olmalı."
        steps = []
        for item in raw:
            extra = item.get("args_json") or "{}"
            parsed = json.loads(extra) if isinstance(extra, str) else dict(extra)
            steps.append(routines.Step(str(item["tool"]), parsed if isinstance(parsed, dict) else {}))
        routine = _store().propose(str(args.get("name", "")), steps, _spec_of,
                                   every_minutes=int(args.get("every_minutes", 60)),
                                   max_runs_per_day=int(args.get("max_runs_per_day", 4)))
    except (routines.RoutineError, KeyError, TypeError, ValueError) as exc:
        return f"Hata: {exc}" if isinstance(exc, routines.RoutineError) else "Hata: Rutin tanımı geçersiz."
    note = feature_status.closed_note("routines")
    return (f"Rutin '{routine.name}' ({routine.id}) onay bekliyor. Kullanıcı HUD'dan onaylayana kadar çalışmaz; "
            f"her {routine.every_minutes} dk, günde en çok {routine.max_runs_per_day}."
            + (f" UYARI: {note}" if note else ""))


def routine_list(args: dict) -> str:
    items = _store().list()
    if not items:
        return "Kayıtlı rutin yok."
    store = _store()
    return "\n".join(f"{r.id} {r.name} [{store.state_of(r.id)}] her {r.every_minutes} dk — "
                     + ", ".join(s.tool for s in r.steps) for r in items)


TOOLS = [
    ToolDef("routine_propose", "L3 rutin ÖNERİSİ oluşturur (sabit adım listesi + aralık). Onay yalnızca kullanıcıdan "
            "HUD'da gelir; onaylanana kadar çalışmaz. Yalnızca okuma ve geri alınabilir yazma araçları.",
            object_schema({"name": STR, "every_minutes": INT, "max_runs_per_day": INT, "steps": {
                "type": "ARRAY", "items": object_schema({"tool": STR, "args_json": STR}, ["tool"])}},
                ["name", "steps"]), routine_propose, risk="write", timeout_s=15),
    ToolDef("routine_list", "Rutinleri ve durumlarını (pending/approved/disabled) listeler.",
            object_schema(), routine_list, risk="read", timeout_s=10),
]
