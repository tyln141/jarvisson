"""LLM provider abstraction (Phase 8): fallback chains, health cooldown, egress gate.

STATUS: library + tests only, NOT wired into the runtime (``core/runtime.py`` builds
``LLMClient`` with its default Gemini backend). Only Gemini is implemented and it is already
reached through ``LLMClient``; the other providers are catalogued but NOT implemented and
cannot be enabled without a user decision and a stored key, so routing through this module
would add no capability today.  See docs/development/providers-status.md.
Rules enforced here (when it is used):

* a provider is used only if the user enabled it, it is healthy and not cooling down
* an external provider never receives text that looks like a secret/API key
* every call to an external provider is reported (provider, model, size) so the HUD can show it
* ``as_backend`` plugs into ``LLMClient``, so token budgets and recording keep working
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from .redaction import SECRET_VALUE_RE

FAILURES_TO_COOLDOWN = 3
COOLDOWN_S = 600.0


class ProviderError(RuntimeError):
    pass


class LLMProvider(Protocol):
    name: str
    external: bool
    needs_key: bool
    models: dict[str, str]

    def generate(self, model: str, prompt: str, system: str | None) -> tuple[str, int, int]: ...
    def health(self) -> bool: ...


@dataclass(frozen=True)
class KnownProvider:
    name: str
    external: bool
    needs_key: bool
    implemented: bool
    note: str = ""


KNOWN_PROVIDERS = (
    KnownProvider("gemini", True, True, True, "mevcut sağlayıcı"),
    KnownProvider("anthropic", True, True, False, "güçlü akıl yürütme/kod; ayrı onay + DPAPI anahtarı"),
    KnownProvider("openai", True, True, False, "ayrı onay + DPAPI anahtarı"),
    KnownProvider("groq", True, True, False, "hızlı/ucuz sınıflandırma; ayrı onay + DPAPI anahtarı"),
    KnownProvider("ollama", False, False, False, "yerel, gizlilik; RTX 2060 6 GB ile sınırlı model boyutu"),
)


class CallableProvider:
    def __init__(self, name: str, backend: Callable[[str, str, str | None], tuple[str, int, int]], *,
                 external: bool = False, needs_key: bool = False, health: Callable[[], bool] = lambda: True,
                 models: dict[str, str] | None = None) -> None:
        self.name, self.external, self.needs_key = name, external, needs_key
        self.models = dict(models or {})
        self._backend, self._health = backend, health

    def generate(self, model: str, prompt: str, system: str | None) -> tuple[str, int, int]:
        return self._backend(model, prompt, system)

    def health(self) -> bool:
        try:
            return bool(self._health())
        except Exception:
            return False


@dataclass
class _Slot:
    provider: Any
    enabled: bool = False
    failures: int = 0
    cooldown_until: float = 0.0
    last_error: str = ""


class ProviderRouter:
    def __init__(self, chains: dict[str, list[str]] | None = None, *, clock: Callable[[], float] = time.time,
                 on_egress: Callable[[str, str, int], None] | None = None,
                 has_key: Callable[[str], bool] = lambda name: False) -> None:
        self.chains = {tier: list(names) for tier, names in (chains or {"fast": ["gemini"]}).items()}
        self.clock = clock
        self.on_egress = on_egress
        self.has_key = has_key
        self._slots: dict[str, _Slot] = {}
        self._lock = threading.RLock()

    # ── registration / user decisions ───────────────────────────────────────
    def register(self, provider: Any, *, enabled: bool = False) -> None:
        with self._lock:
            self._slots[provider.name] = _Slot(provider, enabled)

    def enable(self, name: str) -> bool:
        with self._lock:
            slot = self._slots.get(name)
            if slot is None or (slot.provider.needs_key and not self.has_key(name)):
                return False
            slot.enabled = True
            return True

    def disable(self, name: str) -> bool:
        with self._lock:
            slot = self._slots.get(name)
            if slot is None:
                return False
            slot.enabled = False
            return True

    def status(self) -> dict[str, dict[str, Any]]:
        now = self.clock()
        with self._lock:
            return {name: {"enabled": s.enabled, "external": s.provider.external, "healthy": s.provider.health(),
                           "cooling_down": s.cooldown_until > now, "failures": s.failures}
                    for name, s in self._slots.items()}

    # ── routing ─────────────────────────────────────────────────────────────
    def _chain(self, tier: str) -> list[str]:
        return self.chains.get(tier) or self.chains.get("fast") or list(self._slots)

    def generate(self, tier: str, prompt: str, system: str | None = None) -> tuple[str, int, int]:
        sensitive = bool(SECRET_VALUE_RE.search(prompt or "") or SECRET_VALUE_RE.search(system or ""))
        now = self.clock()
        for name in self._chain(tier):
            with self._lock:
                slot = self._slots.get(name)
            if slot is None or not slot.enabled or slot.cooldown_until > now or not slot.provider.health():
                continue
            provider = slot.provider
            if provider.external and sensitive:
                continue  # secrets never leave the machine
            model = provider.models.get(tier) or provider.models.get("fast") or ""
            try:
                result = provider.generate(model, prompt, system)
            except Exception as exc:
                with self._lock:
                    slot.failures += 1
                    slot.last_error = type(exc).__name__
                    if slot.failures >= FAILURES_TO_COOLDOWN:
                        slot.cooldown_until = self.clock() + COOLDOWN_S
                        slot.failures = 0
                continue
            with self._lock:
                slot.failures = 0
            if provider.external and self.on_egress is not None:
                self.on_egress(provider.name, model, len(prompt or "") + len(system or ""))
            return result
        raise ProviderError("Hiçbir sağlayıcı yanıt veremedi (kapalı, sağlıksız, beklemede veya veri gönderimine uygun değil).")

    def as_backend(self, model_router: Any) -> Callable[[str, str, str | None], tuple[str, int, int]]:
        """Adapter for ``LLMClient``: maps the Gemini model name it picked back to its tier."""
        by_model = {model: tier for tier, model in model_router.models.items()}

        def backend(model: str, prompt: str, system: str | None) -> tuple[str, int, int]:
            return self.generate(by_model.get(model, "fast"), prompt, system)

        return backend
