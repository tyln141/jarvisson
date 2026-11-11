"""Model routing + token budget. Every non-Live LLM call goes through ``LLMClient``.

Budgets are in *tokens* (provider prices change; keep prices out of code).
Warning at 80 %, hard stop at 100 %, and above 80 % of the daily budget the
router automatically downgrades "strong" requests to a cheaper tier.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from .events import EventBus
from .jobs import default_data_dir

DEFAULT_MODELS = {
    "lite": "models/gemini-2.5-flash-lite",
    "fast": "models/gemini-2.5-flash",
    "strong": "models/gemini-2.5-pro",
}
DEFAULT_LIMITS = {"daily": 1_000_000, "monthly": 20_000_000, "per_task": 150_000}


class BudgetExceeded(RuntimeError):
    pass


class BudgetManager:
    def __init__(self, path: Path | str | None = None, limits: dict | None = None,
                 bus: EventBus | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path) if path else default_data_dir() / "jarvis.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.limits = dict(DEFAULT_LIMITS, **(limits or {}))
        self.bus = bus or EventBus()
        self.clock = clock
        self._lock = threading.RLock()
        self._warned: set[str] = set()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS usage(ts REAL, day TEXT, month TEXT, model TEXT, task_id TEXT,"
            " tokens_in INTEGER, tokens_out INTEGER)")
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _day(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def _sum(self, column: str, value: str) -> int:
        with self._lock:
            row = self._db.execute(
                f"SELECT COALESCE(SUM(tokens_in+tokens_out),0) FROM usage WHERE {column}=?", (value,)).fetchone()
        return int(row[0])

    def used_today(self) -> int:
        return self._sum("day", self._day())

    def used_month(self) -> int:
        return self._sum("month", self._day()[:7])

    def used_task(self, task_id: str) -> int:
        return self._sum("task_id", task_id) if task_id else 0

    def ratio(self) -> float:
        return max(self.used_today() / self.limits["daily"], self.used_month() / self.limits["monthly"])

    def status(self) -> dict:
        return {"daily_used": self.used_today(), "daily_limit": self.limits["daily"],
                "monthly_used": self.used_month(), "monthly_limit": self.limits["monthly"],
                "ratio": round(self.ratio(), 3), "level": "stop" if self.ratio() >= 1 else
                ("warn" if self.ratio() >= 0.8 else "ok")}

    def check(self, task_id: str | None, estimate: int) -> str:
        """Raise BudgetExceeded when the call would cross a hard limit; else 'ok'|'warn'."""
        if self.used_today() + estimate > self.limits["daily"]:
            raise BudgetExceeded("Günlük token bütçesi doldu.")
        if self.used_month() + estimate > self.limits["monthly"]:
            raise BudgetExceeded("Aylık token bütçesi doldu.")
        if task_id and self.used_task(task_id) + estimate > self.limits["per_task"]:
            raise BudgetExceeded("Bu görevin token bütçesi doldu.")
        level = "warn" if self.ratio() >= 0.8 else "ok"
        if level == "warn":
            key = f"{self._day()}:warn"
            if key not in self._warned:
                self._warned.add(key)
                self.bus.publish("budget.warning", **self.status())
        return level

    def record(self, model: str, task_id: str | None, tokens_in: int, tokens_out: int) -> None:
        day = self._day()
        with self._lock:
            self._db.execute("INSERT INTO usage VALUES(?,?,?,?,?,?,?)",
                             (self.clock(), day, day[:7], model, task_id or "", int(tokens_in), int(tokens_out)))
            self._db.commit()
        self.bus.publish("budget.usage", model=model, **self.status())


class ModelRouter:
    def __init__(self, models: dict | None = None) -> None:
        self.models = dict(DEFAULT_MODELS, **(models or {}))

    def tier(self, kind: str, complexity: int = 1) -> str:
        if kind in ("classify", "summarize", "extract"):
            return "lite"
        if kind in ("code", "architecture", "debug"):
            return "strong" if complexity >= 2 else "fast"
        if kind == "plan":
            return "strong" if complexity >= 3 else "fast"
        return "fast"

    def pick(self, kind: str, complexity: int = 1, budget_ratio: float = 0.0) -> str:
        tier = self.tier(kind, complexity)
        if budget_ratio >= 0.8 and tier == "strong":
            tier = "fast"
        if budget_ratio >= 0.95 and tier == "fast":
            tier = "lite"
        return self.models[tier]


Backend = Callable[[str, str, str | None], tuple[str, int, int]]


class LLMClient:
    def __init__(self, router: ModelRouter, budget: BudgetManager, backend: Backend | None = None,
                 api_key_getter: Callable[[], str] | None = None) -> None:
        self.router = router
        self.budget = budget
        self._backend = backend
        self._api_key_getter = api_key_getter
        self._client = None

    def _default_backend(self, model: str, prompt: str, system: str | None) -> tuple[str, int, int]:
        from google import genai
        from google.genai import types

        if self._client is None:
            key = self._api_key_getter() if self._api_key_getter else ""
            if not key:
                raise RuntimeError("Hata: Gemini API anahtarı yok.")
            self._client = genai.Client(api_key=key)
        config = types.GenerateContentConfig(system_instruction=system, temperature=0.2) if system else \
            types.GenerateContentConfig(temperature=0.2)
        response = self._client.models.generate_content(model=model, contents=prompt, config=config)
        usage = getattr(response, "usage_metadata", None)
        from .live_usage import planner_tokens

        t_in, t_out = planner_tokens(usage)  # thoughts added to output only when the SDK reports them
        return str(getattr(response, "text", "") or ""), t_in, t_out

    def generate(self, kind: str, prompt: str, *, task_id: str | None = None, complexity: int = 1,
                 system: str | None = None) -> str:
        backend = self._backend or self._default_backend
        estimate = int((len(prompt) + len(system or "")) / 3.5) + 500
        self.budget.check(task_id, estimate)
        model = self.router.pick(kind, complexity, self.budget.ratio())
        try:
            text, t_in, t_out = backend(model, prompt, system)
        except Exception:
            fallback = self.router.models["lite"]
            if model == fallback:
                raise
            model = fallback
            text, t_in, t_out = backend(model, prompt, system)
        self.budget.record(model, task_id, t_in or estimate - 500, t_out or len(text) // 3)
        return text
