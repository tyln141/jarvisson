"""Executive briefing: local-data summary, fault-isolated sections, secrets masked, bounded."""

import sys

import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.briefing import compose, runtime_providers

NOW = 1_000_000.0


class ComposeTests(unittest.TestCase):
    def test_sections_keep_a_fixed_order_and_empty_ones_say_so(self):
        text = compose({"approvals": lambda: [], "tasks": lambda: ["3 görev tamamlandı"]}, now=NOW).render()
        self.assertLess(text.index("Görevler"), text.index("Onaylar"))
        self.assertIn("3 görev tamamlandı", text)
        self.assertIn("(yok)", text)

    def test_a_failing_provider_does_not_break_the_briefing(self):
        def boom():
            raise RuntimeError("secret detail")

        text = compose({"tasks": boom, "budget": lambda: ["bütçe %10"]}, now=NOW).render()
        self.assertIn("alınamadı", text)
        self.assertIn("bütçe %10", text)
        self.assertNotIn("secret detail", text)

    def test_secrets_are_masked(self):
        text = compose({"tasks": lambda: ["hedef: GEMINI_API_KEY=AIzaSyA1234567890abcdefghijklmnop"]}, now=NOW).render()
        self.assertNotIn("AIzaSyA1234567890", text)

    def test_output_is_bounded(self):
        text = compose({"tasks": lambda: [f"satır {i} " + "x" * 80 for i in range(200)]}, now=NOW).render(max_chars=1500)
        self.assertLessEqual(len(text), 1600)
        self.assertIn("daha", text)

    def test_states_that_it_uses_local_data_only(self):
        self.assertIn("yerel", compose({}, now=NOW).render().lower())


class RuntimeProviderTests(unittest.TestCase):
    def runtime(self):
        rows = {
            None: [{"id": "a", "goal": "rapor hazırla", "status": "completed", "finished": NOW - 3600},
                   {"id": "b", "goal": "eski iş", "status": "completed", "finished": NOW - 3 * 86400},
                   {"id": "c", "goal": "hatalı iş", "status": "failed", "finished": NOW - 600}],
            "running": [{"id": "d", "goal": "çalışan iş", "status": "running", "progress": 0.5}],
            "queued": [{"id": "e", "goal": "sıradaki", "status": "queued"}],
            "interrupted": [{"id": "f", "goal": "yarım kalan", "status": "interrupted"}],
        }
        store = SimpleNamespace(list=lambda status=None, limit=50: rows.get(status, []))
        budget = SimpleNamespace(status=lambda: {"ratio": 0.42, "level": "ok", "daily_used": 420, "daily_limit": 1000,
                                                 "monthly_used": 0, "monthly_limit": 1})
        memory = SimpleNamespace(pending=lambda scopes, limit=50: [{"key": "task/1"}, {"key": "task/2"}])
        skills = SimpleNamespace(scan=lambda: [SimpleNamespace(name="x", state="quarantined"),
                                               SimpleNamespace(name="y", state="approved")])
        return SimpleNamespace(store=store, budget=budget, memory=memory, skills=skills,
                               active_scope=lambda: "global")

    def test_summarises_tasks_budget_memory_and_skills(self):
        text = compose(runtime_providers(self.runtime(), now=lambda: NOW), now=NOW).render()
        self.assertIn("1 tamamlandı", text)       # only the last 24 h
        self.assertIn("1 başarısız", text)
        self.assertIn("çalışan iş", text)
        self.assertIn("sıradaki", text)
        self.assertIn("yarım kalan", text)
        self.assertIn("%42", text)
        self.assertIn("2 öğrenilen", text)
        self.assertIn("1 skill", text)

    def test_missing_attributes_degrade_gracefully(self):
        text = compose(runtime_providers(SimpleNamespace()), now=NOW).render()
        self.assertIn("alınamadı", text)


class ToolTests(unittest.TestCase):
    def test_tool_is_read_only_and_works(self):
        from unittest.mock import patch

        from core.dynamic_tools import discover
        from tools import briefing_tools
        tools = {t.name: t for t in discover("tools").tools}
        self.assertEqual(tools["executive_briefing"].risk, "read")
        runtime = RuntimeProviderTests().runtime()
        with patch("core.runtime.get", lambda: runtime):
            text = briefing_tools.executive_briefing({})
        self.assertIn("Görevler", text)


if __name__ == "__main__":
    unittest.main()
