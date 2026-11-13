"""Agent Core tools: delegation, task control, skills, project memory, budget."""

from __future__ import annotations

import time

from core import runtime
from core.lifecycle import state_of_job
from core.dynamic_tools import ToolDef, object_schema

STR = {"type": "STRING"}
NUM = {"type": "NUMBER"}


def _fmt_job(job: dict) -> str:
    pct = int(float(job.get("progress") or 0) * 100)
    msg = f" — {job['message']}" if job.get("message") else ""
    state = f"/{state_of_job(job).value}" if job.get("kind") == "goal" else ""
    return f"{job['id']} [{job['status']}{state} %{pct}] {job['goal'][:80]}{msg}"


def delegate_task(args: dict) -> str:
    rt = runtime.get()
    goal = str(args.get("goal", "")).strip()
    if len(goal) < 4:
        return "Hata: Görev hedefi çok kısa."
    job_id = rt.orchestrator.submit_goal(goal, priority=int(args.get("priority") or 5))
    return f"Görev arka planda başlatıldı (id: {job_id}). Bittiğinde haber verilecek; bu sırada konuşmaya devam edebilirsin."


def list_tasks(args: dict) -> str:
    rt = runtime.get()
    jobs = rt.store.list(str(args.get("status") or "") or None, limit=int(args.get("limit") or 10))
    return "\n".join(_fmt_job(j) for j in jobs) or "Kayıtlı görev yok."


def task_status(args: dict) -> str:
    job = runtime.get().store.get(str(args.get("job_id", "")))
    if not job:
        return "Hata: Görev bulunamadı."
    tail = f"\nSonuç: {job['result'][:400]}" if job["result"] else (f"\nHata: {job['error']}" if job["error"] else "")
    return _fmt_job(job) + tail


def cancel_task(args: dict) -> str:
    ok = runtime.get().jobs.cancel(str(args.get("job_id", "")))
    return "Görev iptal edildi." if ok else "Hata: Görev bulunamadı veya zaten bitti."


def pause_task(args: dict) -> str:
    ok = runtime.get().orchestrator.pause(str(args.get("job_id", "")))
    return ("Görev duraklatıldı (çalışan adım biter, sonraki başlamaz)." if ok
            else "Hata: Yalnızca çalışan bir hedef görevi duraklatılabilir.")


def resume_task(args: dict) -> str:
    rt = runtime.get()
    job_id = str(args.get("job_id", ""))
    job = rt.store.get(job_id)
    if rt.orchestrator.resume(job_id):
        return ("Duraklatılan görev devam ediyor." if job and job["status"] == "running"
                else "Görev kaldığı yerden yeniden kuyruğa alındı.")
    if job and job.get("kind") != "goal" and rt.jobs.resume(job_id):
        return "Görev yeniden kuyruğa alındı."
    return "Hata: Yalnızca duraklatılmış veya 'interrupted' görev devam ettirilebilir."


def use_skill(args: dict) -> str:
    return runtime.get().skills.load(str(args.get("name", "")))


def set_active_project(args: dict) -> str:
    name = str(args.get("name", "global")).strip() or "global"
    runtime.get().state["active_project"] = name
    return f"Aktif proje: {name}."


def project_memory_save(args: dict) -> str:
    rt = runtime.get()
    try:
        rt.memory.put(rt.active_scope(), str(args.get("key", "")), str(args.get("value", "")), source="model")
    except ValueError as exc:
        return f"Hata: {exc}"
    return f"Kaydedildi ({rt.active_scope()})."


def project_memory_search(args: dict) -> str:
    rt = runtime.get()
    scopes = ("global",) if rt.active_scope() == "global" else ("global", rt.active_scope())
    return rt.memory.context_for(str(args.get("query", "")), scopes) or "İlgili kayıt yok."


def budget_status(args: dict) -> str:
    s = runtime.get().budget.status()
    return (f"Bugün {s['daily_used']:,}/{s['daily_limit']:,} token, bu ay {s['monthly_used']:,}/{s['monthly_limit']:,}. "
            f"Durum: {s['level']}.")


TOOLS = [
    ToolDef("delegate_task",
            "Çok adımlı veya uzun bir isteği arka planda yürütülecek göreve çevirir; sesli sohbeti bloke etmez. "
            "Tek araçla bitecek basit isteklerde KULLANMA.",
            object_schema({"goal": STR, "priority": NUM}, ["goal"]), delegate_task, risk="write"),
    ToolDef("list_tasks", "Arka plan görevlerini listeler.", object_schema({"status": STR, "limit": NUM}),
            list_tasks, risk="read"),
    ToolDef("task_status", "Bir arka plan görevinin durumunu ve sonucunu verir.",
            object_schema({"job_id": STR}, ["job_id"]), task_status, risk="read"),
    ToolDef("cancel_task", "Çalışan veya kuyruktaki arka plan görevini gerçekten iptal eder.",
            object_schema({"job_id": STR}, ["job_id"]), cancel_task, risk="write"),
    ToolDef("pause_task", "Çalışan bir hedef görevini sonraki adımdan önce duraklatır.",
            object_schema({"job_id": STR}, ["job_id"]), pause_task, risk="write"),
    ToolDef("resume_task", "Duraklatılmış veya kapanışta yarım kalan (interrupted) görevi devam ettirir.",
            object_schema({"job_id": STR}, ["job_id"]), resume_task, risk="write"),
    ToolDef("use_skill", "Onaylı bir skill'in yönergelerini yükler.",
            object_schema({"name": STR}, ["name"]), use_skill, risk="read"),
    ToolDef("set_active_project", "Proje bazlı hafıza için aktif projeyi seçer ('global' = proje yok).",
            object_schema({"name": STR}, ["name"]), set_active_project, risk="write"),
    ToolDef("project_memory_save", "Aktif projenin hafızasına not kaydeder (global hafızayla karışmaz).",
            object_schema({"key": STR, "value": STR}, ["key", "value"]), project_memory_save, risk="write"),
    ToolDef("project_memory_search", "Aktif proje ve global hafızada arar.",
            object_schema({"query": STR}, ["query"]), project_memory_search, risk="read"),
    ToolDef("budget_status", "API token bütçesi kullanımını verir.", object_schema(), budget_status, risk="read"),
]
