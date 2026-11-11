"""Tk-free view model: turns Runtime / UI state into plain data for the panels.

Kept separate so it is unit-testable and so the Tk layer stays a thin renderer.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Any

ACTIVE = ("queued", "running")
STATUS_TR = {"queued": "sırada", "running": "çalışıyor", "completed": "tamamlandı", "failed": "başarısız",
             "cancelled": "iptal", "interrupted": "yarıda kaldı"}


class HudViewModel:
    def __init__(self, runtime, ui=None, workspace=None, history: int = 200) -> None:
        self.runtime, self.ui, self.workspace = runtime, ui, workspace
        self.chat: deque[str] = deque(maxlen=history)

    # chat ------------------------------------------------------------------
    def add_chat(self, text: str) -> None:
        self.chat.append(str(text))

    # tasks -----------------------------------------------------------------
    def active_tasks(self) -> list[dict]:
        rows = []
        for status in ACTIVE:
            rows += self.runtime.store.list(status, 20)
        return [self._task(r) for r in rows]

    def previous_tasks(self, limit: int = 12) -> list[dict]:
        done = [r for r in self.runtime.store.list(None, 60) if r["status"] not in ACTIVE]
        return [self._task(r) for r in done[:limit]]

    @staticmethod
    def _task(row: dict) -> dict:
        return {"id": row["id"], "goal": row["goal"], "status": row["status"],
                "status_tr": STATUS_TR.get(row["status"], row["status"]),
                "progress": max(0.0, min(1.0, float(row.get("progress") or 0))),
                "message": row.get("message") or "", "resource": row.get("resource") or "default"}

    def steps(self, job_id: str) -> list[str]:
        """Planner steps recorded in the job checkpoint, if any."""
        import json
        job = self.runtime.store.get(job_id) or {}
        try:
            data = json.loads(job.get("checkpoint") or "{}")
        except ValueError:
            return []
        steps = data.get("steps") or data.get("plan") or []
        return [str(s.get("tool", s) if isinstance(s, dict) else s) for s in steps][:12]

    def cancel(self, job_id: str) -> bool:
        return self.runtime.jobs.cancel(job_id)

    # approvals -------------------------------------------------------------
    def pending_approvals(self) -> list[tuple[str, str]]:
        meta = getattr(self.ui, "approval_meta", {}) if self.ui else {}
        return [(title, detail) for title, detail in meta.values()]

    # projects / memory / skills -------------------------------------------
    def projects(self) -> dict:
        roots = [str(r) for r in self.workspace.roots()] if self.workspace else []
        return {"active": self.runtime.state.get("active_project", "global"), "workspaces": roots}

    def project_memory(self, limit: int = 8) -> list[str]:
        items = self.runtime.memory.list(self.runtime.active_scope(), limit)
        return [f"{i['key']}: {i['value']}" + ("" if i["trust"] == "trusted" else "  (doğrulanmamış)") for i in items]

    def skills(self) -> list[dict]:
        return [{"name": s.name, "state": s.state, "description": s.description, "warnings": list(s.warnings),
                 "errors": list(s.errors)} for s in self.runtime.skills.scan()]

    def approve_skill(self, name: str) -> bool:
        return self.runtime.skills.approve(name)

    def block_skill(self, name: str) -> None:
        self.runtime.skills.block(name)

    def tools(self) -> list[str]:
        return sorted(self.runtime.registry.names())

    # status ----------------------------------------------------------------
    @staticmethod
    def live_usage_status() -> dict[str, Any]:
        """Observation only: never part of the budget ratio/level. Unknown values read 'bilinmiyor'."""
        from core import features, live_usage

        if not features.is_enabled("live_usage"):
            return {"state": "kapalı", "text": "Live kullanım: kapalı", "fields": {}}
        latest = live_usage.latest_observation()
        if not latest:
            return {"state": "gözlemleniyor", "text": "Live kullanım: gözlemleniyor (doğrulanmadı)", "fields": {}}
        fields = {name: ("bilinmiyor" if value is None else value) for name, value in latest["fields"].items()}
        return {"state": "gözlemleniyor",
                "text": "Live kullanım (gözlem, bütçeye dahil değil): "
                        f"toplam {fields['total_token_count']}, girdi {fields['prompt_token_count']}, "
                        f"çıktı {fields['response_token_count']}, düşünme {fields['thoughts_token_count']}",
                "fields": fields}

    def status(self) -> dict[str, Any]:
        budget = self.runtime.budget.status()
        return {"state": getattr(self.ui, "_jarvis_state", "—") if self.ui else "—",
                "live_usage": self.live_usage_status(),
                "budget_ratio": budget["ratio"], "budget_level": budget["level"],
                "active": len(self.active_tasks()), "approvals": len(self.pending_approvals()),
                "time": time.strftime("%H:%M")}
