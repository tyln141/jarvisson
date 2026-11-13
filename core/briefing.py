"""Executive briefing (Phase 8): one bounded, read-only summary built from LOCAL data only.

Each section comes from an injected provider; a failing provider degrades to "alınamadı"
without leaking its error text. Free text is secret-masked. No network, no model call.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .redaction import mask_secrets

TITLES = {"tasks": "Görevler", "approvals": "Onaylar", "budget": "Bütçe", "memory": "Hafıza",
          "skills": "Skiller", "routines": "Rutinler", "grants": "İzin paketleri"}
DAY = 86400.0
Provider = Callable[[], list[str]]


@dataclass
class Briefing:
    generated: float
    sections: list[tuple[str, list[str]]] = field(default_factory=list)

    def render(self, max_chars: int = 2500) -> str:
        stamp = time.strftime("%H:%M", time.localtime(self.generated))
        lines = [f"[YÖNETİCİ ÖZETİ — {stamp}] (yalnızca yerel veri; dış kaynak kullanılmadı)"]
        for title, items in self.sections:
            lines.append(f"{title}:")
            lines += [f"  {item}" for item in items] or ["  (yok)"]
        out, used = [], 0
        for index, line in enumerate(lines):
            if used + len(line) + 1 > max_chars - 40:
                out.append(f"  … {len(lines) - index} satır daha")
                break
            out.append(line)
            used += len(line) + 1
        return "\n".join(out)


def compose(providers: dict[str, Provider], *, now: float | None = None) -> Briefing:
    briefing = Briefing(time.time() if now is None else now)
    order = [key for key in TITLES if key in providers] + [key for key in providers if key not in TITLES]
    for key in order:
        try:
            items = [mask_secrets(str(line)) for line in providers[key]()]
        except Exception:  # never echo the error: it may carry paths or secrets
            items = ["alınamadı"]
        briefing.sections.append((TITLES.get(key, key.capitalize()), items))
    return briefing


def runtime_providers(runtime: Any, *, now: Callable[[], float] = time.time,
                      extra: dict[str, Provider] | None = None) -> dict[str, Provider]:
    def tasks() -> list[str]:
        store = runtime.store
        cutoff = now() - DAY
        finished = [r for r in store.list(None, 100) if (r.get("finished") or 0) >= cutoff]
        done = sum(1 for r in finished if r["status"] == "completed")
        failed = [r for r in finished if r["status"] == "failed"]
        lines = [f"Son 24 saat: {done} tamamlandı, {len(failed)} başarısız"]
        lines += [f"başarısız: {r['goal'][:60]}" for r in failed[:3]]
        lines += [f"çalışıyor: {r['goal'][:60]} (%{int(float(r.get('progress') or 0) * 100)})"
                  for r in store.list("running", 5)]
        lines += [f"sırada: {r['goal'][:60]}" for r in store.list("queued", 3)]
        lines += [f"yarım kalan: {r['goal'][:60]}" for r in store.list("interrupted", 3)]
        return lines

    def budget() -> list[str]:
        s = runtime.budget.status()
        # wording avoids the words the secret masker keys on (it would blank the whole line)
        return [f"Kullanım %{int(s['ratio'] * 100)} ({s['level']}); bugün {s['daily_used']}/{s['daily_limit']}"]

    def memory() -> list[str]:
        scopes = list(dict.fromkeys([runtime.active_scope(), "global"]))
        count = len(runtime.memory.pending(scopes, 50))
        return [f"{count} öğrenilen kayıt onay bekliyor"] if count else []

    def skills() -> list[str]:
        waiting = [s for s in runtime.skills.scan() if s.state in ("quarantined", "changed")]
        return [f"{len(waiting)} skill onay bekliyor"] if waiting else []

    providers: dict[str, Provider] = {"tasks": tasks, "budget": budget, "memory": memory, "skills": skills}
    providers.update(extra or {})
    return providers
