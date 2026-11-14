"""Tk-free view model: turns Runtime / UI state into plain data for the panels.

Kept separate so it is unit-testable and so the Tk layer stays a thin renderer.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from typing import Any

from core import attachments as attachments_mod
from core.lifecycle import state_of_job
from core.redaction import redact

from . import components as components_mod
from .resources import UNKNOWN

NOT_VERIFIED_TEXT = "Not verified"
ACTIVE = ("queued", "running")
STATUS_TR = {"queued": "sırada", "running": "çalışıyor", "completed": "tamamlandı", "failed": "başarısız",
             "cancelled": "iptal", "interrupted": "yarıda kaldı"}
MAX_ATTACHMENTS = 10
SECRET_FILE_RE = re.compile(r"(?i)^(\.env.*|id_(rsa|dsa|ecdsa|ed25519).*|.*\.(pem|key|pfx|p12|kdbx))$")
CONNECTION_LABELS = {"LISTENING": "çevrimiçi", "SPEAKING": "çevrimiçi", "THINKING": "çevrimiçi",
                     "ERROR": "hata", "INITIALISING": "bağlanıyor", "PAUSED": "duraklatıldı"}
_DROP_RE = re.compile(r'\{([^}]*)\}|"([^"]*)"|(\S+)')


def parse_drop_paths(data: str) -> list[str]:
    """Paths from a Tk drag-and-drop payload ({braced names with spaces} / "quoted" / bare)."""
    paths = []
    for braced, quoted, bare in _DROP_RE.findall(data or ""):
        item = braced or quoted or bare.strip("{}")
        if item:
            paths.append(item)
    return paths


class HudViewModel:
    def __init__(self, runtime, ui=None, workspace=None, history: int = 200, agent_core=None,
                 sampler=None, attachment_store=None) -> None:
        self.runtime, self.ui, self.workspace = runtime, ui, workspace
        self.agent_core, self.sampler = agent_core, sampler
        self.attachment_store = attachment_store or attachments_mod.shared()
        self.chat: deque[str] = deque(maxlen=history)
        self.attachments: list[str] = []
        self.attach_errors: dict[str, str] = {}

    def close(self) -> None:
        if self.sampler is not None:
            self.sampler.stop()

    # chat ------------------------------------------------------------------
    def add_chat(self, text: str) -> None:
        self.chat.append(str(text))

    # tasks -----------------------------------------------------------------
    def active_tasks(self) -> list[dict]:
        return [self._task(r) for r in self.runtime.store.list("running", 20)]

    def queued_tasks(self) -> list[dict]:
        """Waiting goals in the order the scheduler will start them."""
        rows = sorted(self.runtime.store.list("queued", 100), key=lambda r: (r["priority"], r["created"]))
        return [dict(self._task(r), priority=r["priority"]) for r in rows]

    def recoverable_tasks(self) -> list[dict]:
        return [self._task(r) for r in self.runtime.store.list("interrupted", 20)]

    def previous_tasks(self, limit: int = 12) -> list[dict]:
        done = [r for r in self.runtime.store.list(None, 60) if r["status"] not in ACTIVE]
        return [self._task(r) for r in done[:limit]]

    def _task(self, row: dict) -> dict:
        paused = self.runtime.orchestrator.is_paused(row["id"])
        return {"id": row["id"], "goal": row["goal"], "status": row["status"], "paused": paused,
                "status_tr": "duraklatıldı" if paused else STATUS_TR.get(row["status"], row["status"]),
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

    def task_detail(self, job_id: str) -> dict | None:
        """Lifecycle state and per-step status. Never includes step arguments or outputs."""
        job = self.runtime.store.get(job_id)
        if not job:
            return None
        try:
            data = json.loads(job.get("checkpoint") or "{}")
        except ValueError:
            data = {}
        data = data if isinstance(data, dict) else {}
        plan: Any = data.get("plan")
        done: Any = data.get("done")
        inflight: Any = data.get("inflight")
        plan = plan if isinstance(plan, list) else []
        done = done if isinstance(done, dict) else {}
        inflight = inflight if isinstance(inflight, list) else []
        steps = []
        for index, step in enumerate(plan, start=1):
            if not isinstance(step, dict):
                continue
            step_id = str(step.get("id") or f"s{index}")
            status = ("tamamlandı" if step_id in done
                      else "çalışıyor" if step_id in inflight else "bekliyor")
            steps.append({"id": step_id, "tool": str(step.get("tool", "?")), "status": status})
        return {"id": job["id"], "goal": job["goal"], "status": job["status"],
                "state": state_of_job(job).value, "paused": self.runtime.orchestrator.is_paused(job_id),
                "progress": float(job.get("progress") or 0), "message": job.get("message") or "",
                "error": redact(job.get("error") or "", max_str=240), "steps": steps,
                "steps_done": sum(1 for s in steps if s["status"] == "tamamlandı")}

    def cancel(self, job_id: str) -> bool:
        return self.runtime.jobs.cancel(job_id)

    def pause(self, job_id: str) -> bool:
        return self.runtime.orchestrator.pause(job_id)

    def resume(self, job_id: str) -> bool:
        if self.runtime.orchestrator.resume(job_id):
            return True
        job = self.runtime.store.get(job_id) or {}
        return bool(job.get("kind") != "goal" and self.runtime.jobs.resume(job_id))

    # tools / history / logs ---------------------------------------------------
    def active_tools(self) -> list[dict]:
        manager = getattr(self.agent_core, "task_manager", None)
        if manager is None:
            return []
        return [{"task_id": r["task_id"], "tool": r["tool_name"]}
                for r in manager.snapshot() if r["status"] == "running"]

    def tool_history(self, limit: int = 30, status: str | None = None) -> list[dict]:
        history = getattr(self.runtime, "history", None)
        return history.recent(limit=limit, status=status) if history is not None else []

    def logs(self, limit: int = 40, levels: tuple[str, ...] | None = None) -> list[str]:
        entries: list[Any] = list(getattr(self.ui, "_debug_entries", None) or [])
        rows = [str(text) for level, text in entries if levels is None or level in levels]
        return [redact(row, max_str=300) for row in rows[-limit:]]

    # attachments: picking queues a path; content is read when the command is sent
    def attach_files(self, paths) -> tuple[list[str], list[str]]:
        accepted, rejected = [], []
        self.attach_errors = {}
        for raw in paths:
            path = os.path.abspath(str(raw))
            name = os.path.basename(path)
            reason = ""
            if not os.path.isfile(path):
                reason = "dosya bulunamadı veya klasör"
            elif SECRET_FILE_RE.match(name) or attachments_mod.sensitive_reason(path):
                reason = "hassas dosya (anahtar/.env/kimlik bilgisi benzeri)"
            elif len(self.attachments) >= MAX_ATTACHMENTS:
                reason = f"en fazla {MAX_ATTACHMENTS} dosya eklenebilir"
            if reason:
                rejected.append(path)
                self.attach_errors[path] = reason
            elif path not in self.attachments:
                self.attachments.append(path)
                accepted.append(path)
        return accepted, rejected

    def compose_command(self, text: str) -> str:
        """User text + a bounded, untrusted-data block with the files' content.

        Reading happens here (the user pressed send = consent); only files sent
        become readable by ``attachment_read``. The workspace roots stay untouched.
        """
        if not self.attachments:
            return text
        paths, self.attachments = self.attachments, []
        block, errors = attachments_mod.build_context(self.attachment_store, paths)
        self.attach_errors = dict(e.split(": ", 1) for e in errors if ": " in e)
        return f"{text}\n{block}"

    # approvals -------------------------------------------------------------
    def pending_approvals(self) -> list[tuple[str, str]]:
        meta = getattr(self.ui, "approval_meta", {}) if self.ui else {}
        return [(title, detail) for title, detail in meta.values()]

    def pending_approval_items(self) -> list[dict[str, str]]:
        meta = getattr(self.ui, "approval_meta", {}) if self.ui else {}
        return [{"id": rid, "title": title, "detail": detail}
                for rid, (title, detail) in list(meta.items())]

    def resolve_approval(self, request_id: str, approved: bool) -> bool:
        """HUD click on a pending approval (the only approval channel)."""
        resolver = getattr(self.ui, "resolve_approval", None)
        return bool(resolver(request_id, bool(approved))) if resolver else False

    # projects / memory / skills -------------------------------------------
    def projects(self) -> dict:
        roots = [str(r) for r in self.workspace.roots()] if self.workspace else []
        return {"active": self.runtime.state.get("active_project", "global"), "workspaces": roots}

    def connect_workspace(self, folder: str) -> tuple[bool, str]:
        if self.workspace is None:
            return False, "Çalışma alanı yöneticisi yok."
        try:
            message = f"Proje bağlandı: {self.workspace.add_root(folder)}"
            ok = True
        except ValueError as exc:  # FileGuardError: missing folder, drive root, system folder
            message, ok = str(exc), False
        recorder = getattr(self.agent_core, "record_user_action", None)
        if recorder is not None:  # same audit trail as the model-driven workspace_add
            recorder("workspace_add", {"path": folder}, ok, message)
        return ok, message

    def disconnect_workspace(self, path: str) -> bool:
        if self.workspace is None:
            return False
        name = os.path.basename(os.path.realpath(path))
        removed = self.workspace.remove_root(path)
        if removed and self.runtime.state.get("active_project") == name:
            self.runtime.state["active_project"] = "global"
        return removed

    def activate_project(self, name: str) -> bool:
        """Only 'global' or the folder name of a connected workspace can be activated."""
        known = {p.name for p in self.workspace.roots()} if self.workspace else set()
        if name != "global" and name not in known:
            return False
        self.runtime.state["active_project"] = name
        return True

    def project_memory(self, limit: int = 8) -> list[str]:
        items = self.runtime.memory.list(self.runtime.active_scope(), limit)
        return [f"{i['key']}: {i['value']}" + ("" if i["trust"] == "trusted" else "  (doğrulanmamış)") for i in items]

    # external feed sources (approval is HUD-only) ------------------------------
    @staticmethod
    def feed_sources() -> list[dict[str, str]]:
        from tools import feed_tools
        return [{"url": url, "state": state} for url, state in feed_tools._sources().all().items()]

    @staticmethod
    def feed_approve(url: str) -> bool:
        from tools import feed_tools
        return feed_tools._sources().approve(url)

    @staticmethod
    def feed_remove(url: str) -> bool:
        from tools import feed_tools
        return feed_tools._sources().remove(url)

    # L3 routines (approval is HUD-only) --------------------------------------
    @staticmethod
    def routines() -> list[dict[str, Any]]:
        from core import routines as routines_mod
        store = routines_mod.shared_store()
        return [{"id": r.id, "name": r.name, "state": store.state_of(r.id), "every_minutes": r.every_minutes,
                 "max_runs_per_day": r.max_runs_per_day, "tools": [s.tool for s in r.steps],
                 "last_status": r.last_status} for r in store.list()]

    @staticmethod
    def routine_approve(routine_id: str) -> bool:
        from core import routines as routines_mod
        return routines_mod.shared_store().approve(routine_id)

    @staticmethod
    def routine_disable(routine_id: str) -> bool:
        from core import routines as routines_mod
        return routines_mod.shared_store().disable(routine_id)

    @staticmethod
    def routine_delete(routine_id: str) -> bool:
        from core import routines as routines_mod
        return routines_mod.shared_store().delete(routine_id)

    # L2 mission grants ---------------------------------------------------------
    @staticmethod
    def autonomy() -> dict[str, Any]:
        from core import policy as policy_mod
        policy = policy_mod.default_policy()
        return {"level": policy.autonomy, "strict_writes": policy.strict_writes,
                "grants_enabled": policy.autonomy == "L2" and policy.strict_writes}

    def grant_candidates(self, job_id: str) -> list[str]:
        """`write` tools in the mission plan (the only kind a grant can ever cover)."""
        detail = self.task_detail(job_id) or {}
        names: list[str] = []
        for step in detail.get("steps", []):
            spec = self.runtime.registry.get(step.get("tool", ""))
            if spec is not None and spec.risk_level == "write" and step["tool"] not in names:
                names.append(step["tool"])
        return names

    def grant_issue(self, job_id: str, minutes: int = 30, max_calls: int = 20) -> dict[str, Any]:
        """User action (HUD button after a confirmation dialog). Never reachable from the model."""
        from core import grants as grants_mod
        state = self.autonomy()
        if not state["grants_enabled"]:
            return {"ok": False, "message": "Görev paketi izni için otonomi L2 ve strict_writes açık olmalı "
                                            f"(şu an {state['level']})."}
        roots = [str(r) for r in self.workspace.roots()] if self.workspace else []
        if not roots:
            return {"ok": False, "message": "İzin paketi bir proje klasörüne bağlanmalı; önce proje bağlayın."}
        tools = self.grant_candidates(job_id)
        if not tools:
            return {"ok": False, "message": "Planda izin paketine alınabilecek 'write' araç yok."}
        try:
            grant = grants_mod.shared().issue(job_id, tools, self.runtime.registry.get, minutes=minutes,
                                              max_calls=max_calls, roots=roots)
        except grants_mod.GrantError as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True, "grant_id": grant.id, "message": grants_mod.shared().describe(grant)}

    @staticmethod
    def grants() -> list[dict[str, str]]:
        from core import grants as grants_mod
        book = grants_mod.shared()
        return [{"id": g.id, "text": book.describe(g)} for g in book.active()]

    @staticmethod
    def grant_revoke(grant_id: str) -> bool:
        from core import grants as grants_mod
        return grants_mod.shared().revoke(grant_id, "kullanıcı")

    # memory panel -------------------------------------------------------------
    def _memory_scopes(self) -> list[str]:
        scopes = [self.runtime.active_scope(), "global"]
        return list(dict.fromkeys(scopes))

    @staticmethod
    def _memory_row(row: dict) -> dict:
        return {"scope": row["scope"], "key": row["key"], "value": row["value"], "kind": row.get("kind", ""),
                "trusted": row.get("trust") == "trusted", "expires": row.get("ttl")}

    def memory_items(self, query: str = "", limit: int = 30) -> list[dict]:
        store, scopes = self.runtime.memory, self._memory_scopes()
        if query.strip():
            rows = store.search(query, tuple(scopes), limit)
        else:
            rows = [r for scope in scopes for r in store.list(scope, limit)][:limit]
        return [self._memory_row(r) for r in rows]

    def memory_pending(self, limit: int = 30) -> list[dict]:
        return [self._memory_row(r) for r in self.runtime.memory.pending(self._memory_scopes(), limit)]

    def memory_approve(self, scope: str, key: str) -> bool:
        return scope in self._memory_scopes() and self.runtime.memory.promote(scope, key)

    def memory_delete(self, scope: str, key: str) -> bool:
        return scope in self._memory_scopes() and self.runtime.memory.delete(scope, key)

    def skills(self) -> list[dict]:
        return [{"name": s.name, "state": s.state, "description": s.description, "warnings": list(s.warnings),
                 "errors": list(s.errors)} for s in self.runtime.skills.scan()]

    def skill_report(self, name: str) -> str:
        """Static security analysis shown in the approval dialog (read-only)."""
        from core.skill_install import analyze
        info = next((s for s in self.runtime.skills.scan() if s.name == name), None)
        if info is None:
            return "Skill bulunamadı."
        try:
            return analyze(info.path, self.runtime.skills).render()
        except Exception as exc:  # the dialog must still open
            return f"Analiz yapılamadı ({type(exc).__name__})."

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

    def resources(self) -> dict[str, Any]:
        return self.sampler.latest() if self.sampler is not None else dict(UNKNOWN)

    def connection(self) -> dict[str, str]:
        state = str(getattr(self.ui, "_jarvis_state", "—")) if self.ui else "—"
        return {"state": state, "label": CONNECTION_LABELS.get(state, "bilinmiyor")}

    def component_signals(self) -> components_mod.Signals:
        """Real readings only; anything unreadable stays ``None`` (never guessed)."""
        from core import features
        from core.jobs import default_data_dir

        ui = self.ui

        def attr(name: str):
            return getattr(ui, name, None) if ui is not None else None

        try:
            from app_config import has_gemini_api_key

            key_present: bool | None = has_gemini_api_key()
        except Exception:
            key_present = None
        try:
            roots: int | None = len(self.workspace.roots()) if self.workspace else 0
        except Exception:
            roots = None
        try:
            tools_count: int | None = len(self.runtime.registry.names())
        except Exception:
            tools_count = None
        writable, free_gb = self._storage_probe(default_data_dir())
        return components_mod.Signals(
            ui_state=attr("_jarvis_state"),
            api_key_present=key_present,
            muted=attr("muted"),
            paused=attr("paused"),
            workspace_roots=roots,
            routines_enabled=features.is_enabled("routines"),
            tools_count=tools_count,
            tools_errors=self._tool_load_errors(),
            storage_writable=writable,
            storage_free_gb=free_gb,
        )

    @staticmethod
    def _storage_probe(path) -> tuple[bool | None, float | None]:
        import shutil

        try:
            writable = os.path.isdir(path) and os.access(path, os.W_OK)
            free = shutil.disk_usage(path).free / 2**30 if os.path.isdir(path) else None
            return writable, free
        except OSError:
            return None, None

    _load_errors: int | None = None

    def _tool_load_errors(self) -> int:
        if self._load_errors is None:
            self._discovery()
        return self._load_errors or 0

    def component_status(self) -> dict[str, Any]:
        items = components_mod.build_components(self.component_signals())
        overall = components_mod.overall(items)
        return {"overall": overall, "components": items}

    # ── page helpers (HUD V2.1 phase B); real sources only ───────────────────
    _modules: dict[str, str] | None = None
    _load_error_names: list[str] | None = None

    def _discovery(self) -> None:
        from core.dynamic_tools import discover

        report = discover()
        self._modules = {t.name: t.handler.__module__.rsplit(".", 1)[-1] for t in report.tools}
        self._load_error_names = sorted(report.errors)
        self._load_errors = len(report.errors)

    def tool_modules(self) -> dict[str, str]:
        if self._modules is None:
            self._discovery()
        return self._modules or {}

    def tool_load_error_names(self) -> list[str]:
        if self._load_error_names is None:
            self._discovery()
        return self._load_error_names or []

    def audit_dir(self):
        core = getattr(self.agent_core, "audit", None)
        directory = getattr(core, "directory", None)
        if directory is not None:
            return directory
        from core.audit import default_audit_dir

        return default_audit_dir()

    def workspace_listing(self, limit: int = 40) -> tuple[list[str], str]:
        """(entries, note). Entries come from the guarded Workspace; never raises."""
        if self.workspace is None or not self.workspace.roots():
            return [], "Bağlı klasör yok."
        try:
            return self.workspace.list_dir(".", limit), ""
        except Exception as exc:
            return [], f"Unavailable: klasör okunamadı ({type(exc).__name__})."

    def attachment_rows(self) -> list[dict[str, Any]]:
        try:
            return [{"id": a.id, "name": a.name, "kind": a.kind, "size": a.size,
                     "note": a.note or ""} for a in self.attachment_store.list()]
        except Exception:
            return []

    def knowledge_rows(self) -> list[dict[str, Any]] | None:
        """Per-scope counts; ``None`` when the index cannot be read.  Never creates the DB."""
        from core.jobs import default_data_dir
        from core.knowledge import KnowledgeBase

        path = default_data_dir() / "knowledge.db"
        if not path.exists():
            return []
        scopes = []  # the knowledge base only has project scopes
        active = self.runtime.active_scope()
        if active.startswith("project:"):
            scopes.append(active)
        try:
            kb = KnowledgeBase(path)
        except Exception:
            return None
        try:
            return [{"scope": s, **kb.status(s)} for s in scopes]
        except Exception:
            return None
        finally:
            kb.close()

    def lane_rows(self) -> list[dict[str, Any]]:
        try:
            limits = dict(self.runtime.jobs.limits)
            running = self.runtime.store.list("running", 500)
            queued = self.runtime.store.list("queued", 500)
        except Exception:
            return []
        rows = []
        for lane, limit in sorted(limits.items()):
            rows.append({"lane": lane, "limit": limit,
                         "running": sum(1 for r in running if (r.get("resource") or "default") == lane),
                         "queued": sum(1 for r in queued if (r.get("resource") or "default") == lane)})
        return rows

    def registered_agents(self) -> list[dict[str, str]]:
        """Future extension point: ``runtime.agents`` (none exists today -> [])."""
        raw = getattr(self.runtime, "agents", None)
        if not raw:
            return []
        rows = []
        for agent in raw:
            data = agent if isinstance(agent, dict) else vars(agent)
            rows.append({
                "name": str(data.get("name", "?")),
                "state": str(data.get("state", NOT_VERIFIED_TEXT)),
                "task": str(data.get("task", "")),
            })
        return rows

    def status(self) -> dict[str, Any]:
        budget = self.runtime.budget.status()
        return {"state": getattr(self.ui, "_jarvis_state", "—") if self.ui else "—",
                "connection": self.connection(), "resources": self.resources(),
                "live_usage": self.live_usage_status(),
                "budget_ratio": budget["ratio"], "budget_level": budget["level"],
                "active": len(self.active_tasks()), "approvals": len(self.pending_approvals()),
                "time": time.strftime("%H:%M")}
