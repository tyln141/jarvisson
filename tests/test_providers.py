"""LLM provider abstraction: fallback chain, health cooldown, egress gate, budget still applies."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.models import BudgetManager, LLMClient, ModelRouter
from core.providers import KNOWN_PROVIDERS, CallableProvider, ProviderError, ProviderRouter

SECRET = "anahtar AIzaSyA1234567890abcdefghijklmnop"  # noqa: S105 - fake key shape for the egress test


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.clock.now = 1000.0
        self.calls = []
        self.egress = []
        self.down = set()

    def provider(self, name, external=False, healthy=True):
        def backend(model, prompt, system):
            self.calls.append((name, model))
            if name in self.down:
                raise RuntimeError(f"{name} down")
            return f"{name}:ok", 10, 5

        return CallableProvider(name, backend, external=external, health=lambda: healthy,
                                models={"lite": f"{name}-lite", "fast": f"{name}-fast", "strong": f"{name}-strong"})

    def router(self, chains=None, **providers):
        router = ProviderRouter(chains or {"fast": ["gemini", "ollama"]}, clock=self.clock,
                                on_egress=lambda name, model, chars: self.egress.append((name, model, chars)))
        for provider, enabled in providers.values():
            router.register(provider, enabled=enabled)
        return router

    def call(self, router, tier="fast", prompt="merhaba", system=None):
        return router.generate(tier, prompt, system)


class RoutingTests(Base):
    def test_first_enabled_provider_in_the_chain_answers(self):
        router = self.router(a=(self.provider("gemini"), True), b=(self.provider("ollama"), True))
        text, t_in, t_out = self.call(router)
        self.assertEqual((text, t_in, t_out), ("gemini:ok", 10, 5))
        self.assertEqual(self.calls, [("gemini", "gemini-fast")])

    def test_failure_falls_back_to_the_next_provider(self):
        self.down.add("gemini")
        router = self.router(a=(self.provider("gemini"), True), b=(self.provider("ollama"), True))
        self.assertEqual(self.call(router)[0], "ollama:ok")

    def test_disabled_providers_are_never_called(self):
        router = self.router(a=(self.provider("gemini"), True), b=(self.provider("ollama"), False))
        self.down.add("gemini")
        with self.assertRaises(ProviderError):
            self.call(router)
        self.assertEqual([c[0] for c in self.calls], ["gemini"])

    def test_unhealthy_providers_are_skipped(self):
        router = self.router(a=(self.provider("gemini", healthy=False), True), b=(self.provider("ollama"), True))
        self.assertEqual(self.call(router)[0], "ollama:ok")
        self.assertEqual([c[0] for c in self.calls], ["ollama"])

    def test_repeated_failures_trigger_a_cooldown_then_recovery(self):
        self.down.add("gemini")
        router = self.router(a=(self.provider("gemini"), True), b=(self.provider("ollama"), True))
        for _ in range(3):
            self.call(router)
        self.calls.clear()
        self.call(router)
        self.assertEqual([c[0] for c in self.calls], ["ollama"])  # gemini is cooling down
        self.clock.now += 3600
        self.down.clear()
        self.calls.clear()
        self.call(router)
        self.assertEqual([c[0] for c in self.calls], ["gemini"])

    def test_every_provider_failing_raises_without_leaking_details(self):
        self.down.update({"gemini", "ollama"})
        router = self.router(a=(self.provider("gemini"), True), b=(self.provider("ollama"), True))
        with self.assertRaises(ProviderError) as ctx:
            self.call(router)
        self.assertNotIn("down", str(ctx.exception))

    def test_unknown_tier_uses_the_default_chain(self):
        router = self.router({"fast": ["gemini"]}, a=(self.provider("gemini"), True))
        self.assertEqual(self.call(router, tier="lite")[0], "gemini:ok")


class EgressTests(Base):
    def test_external_provider_is_reported_to_the_hud(self):
        router = self.router({"fast": ["cloud"]}, a=(self.provider("cloud", external=True), True))
        self.call(router, prompt="selam")
        self.assertEqual(self.egress, [("cloud", "cloud-fast", len("selam"))])

    def test_local_provider_is_not_an_egress(self):
        router = self.router({"fast": ["ollama"]}, a=(self.provider("ollama"), True))
        self.call(router)
        self.assertEqual(self.egress, [])

    def test_external_providers_never_see_secret_looking_text(self):
        router = self.router({"fast": ["cloud", "ollama"]}, a=(self.provider("cloud", external=True), True),
                             b=(self.provider("ollama"), True))
        text = self.call(router, prompt=SECRET)[0]
        self.assertEqual(text, "ollama:ok")
        self.assertEqual([c[0] for c in self.calls], ["ollama"])
        self.assertEqual(self.egress, [])

    def test_secret_text_with_only_external_providers_is_refused(self):
        router = self.router({"fast": ["cloud"]}, a=(self.provider("cloud", external=True), True))
        with self.assertRaises(ProviderError):
            self.call(router, prompt=SECRET)
        self.assertEqual(self.calls, [])

    def test_system_prompt_is_checked_too(self):
        router = self.router({"fast": ["cloud"]}, a=(self.provider("cloud", external=True), True))
        with self.assertRaises(ProviderError):
            self.call(router, prompt="x", system=SECRET)


class EnableTests(Base):
    def test_enabling_needs_a_key_for_providers_that_require_one(self):
        keys = {"anthropic": False}
        router = ProviderRouter({"fast": ["anthropic"]}, clock=self.clock, has_key=lambda name: keys.get(name, True))
        router.register(CallableProvider("anthropic", lambda m, p, s: ("x", 1, 1), external=True, needs_key=True),
                        enabled=False)
        self.assertFalse(router.enable("anthropic"))
        keys["anthropic"] = True
        self.assertTrue(router.enable("anthropic"))
        self.assertTrue(router.disable("anthropic"))
        self.assertFalse(router.status()["anthropic"]["enabled"])

    def test_status_describes_external_and_health(self):
        router = self.router(a=(self.provider("gemini", external=True), True))
        status = router.status()["gemini"]
        self.assertTrue(status["external"])
        self.assertTrue(status["enabled"])

    def test_known_providers_are_listed_but_not_implemented(self):
        self.assertEqual({p.name for p in KNOWN_PROVIDERS}, {"gemini", "anthropic", "openai", "groq", "ollama"})
        self.assertTrue(all(not p.implemented for p in KNOWN_PROVIDERS if p.name != "gemini"))
        self.assertTrue(all(p.external for p in KNOWN_PROVIDERS if p.name != "ollama"))
        ollama = next(p for p in KNOWN_PROVIDERS if p.name == "ollama")
        self.assertFalse(ollama.external)


class BudgetIntegrationTests(Base):
    def test_as_backend_plugs_into_llmclient_and_budget_is_still_recorded(self):
        self.down.add("gemini")
        router = self.router(a=(self.provider("gemini"), True), b=(self.provider("ollama"), True))
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)  # cleanups run last-in-first-out: the database closes before this
        budget = BudgetManager(Path(tmp.name) / "b.db", None, None)
        self.addCleanup(budget.close)
        model_router = ModelRouter()
        client = LLMClient(model_router, budget, backend=router.as_backend(model_router))
        text = client.generate("plan", "bir plan yap")
        self.assertEqual(text, "ollama:ok")
        self.assertEqual(budget.used_today(), 15)


if __name__ == "__main__":
    unittest.main()
