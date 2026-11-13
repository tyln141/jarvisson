import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from core import runtime as rt_module
from core.dynamic_tools import discover, register_all
from core.planner import Plan, Step
from core.tool_registry import ToolRegistry


def wait_for(predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class DynamicDiscoveryTests(unittest.TestCase):
    def test_discovery_finds_agent_tools_and_registers_them(self):
        report = discover("tools")
        self.assertEqual(report.errors, {})
        names = {t.name for t in report.tools}
        self.assertLessEqual({"delegate_task", "list_tasks", "cancel_task", "use_skill"}, names)
        registry = ToolRegistry()
        table = register_all(registry, report.tools)
        self.assertEqual(registry.get("delegate_task").risk_level, "write")
        self.assertEqual(registry.get("list_tasks").risk_level, "read")
        self.assertEqual(set(table), set(registry.names()))

    def test_every_dynamic_tool_has_a_valid_schema_and_unique_name(self):
        tools = discover("tools").tools
        self.assertEqual(len(tools), len({t.name for t in tools}))
        for tool in tools:
            self.assertEqual(tool.parameters.get("type"), "OBJECT", tool.name)
            self.assertIn(tool.risk, {"read", "write", "high", "critical"}, tool.name)

    def test_dynamic_tool_names_are_listed_in_the_prompt(self):
        import re
        prompt = (Path(__file__).resolve().parent.parent / "core" / "prompt.txt").read_text(encoding="utf-8")
        missing = [t.name for t in discover("tools").tools
                   if not re.search(rf"^- .*\b{t.name}\b", prompt, flags=re.MULTILINE)]
        self.assertEqual(missing, [])


class OrchestrationEndToEndTests(unittest.TestCase):
    """delegate_task -> planner (fake LLM) -> executor -> job, with the real stores."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        registry = ToolRegistry()
        register_all(registry, discover("tools").tools)
        plan = json.dumps({"steps": [{"tool": "budget_status", "args": {}, "expect": "token"}]})
        self.runtime = rt_module.build_runtime(
            registry, project_dir=Path(self.dir.name), data_dir=Path(self.dir.name) / "data",
            backend=lambda model, prompt, system: (plan, 100, 20),
        )
        self.runtime.run_tool_sync = lambda name, args, timeout=0: rt_module.get().registry and \
            self.runtime_tool(name, args)
        self.runtime.orchestrator.run_tool = self.runtime.run_tool_sync
        rt_module.set_runtime(self.runtime)
        self.addCleanup(lambda: rt_module.set_runtime(None))
        self.addCleanup(self.runtime.close)

    def runtime_tool(self, name, args):
        return {t.name: t for t in discover("tools").tools}[name].handler(args)

    def test_delegate_runs_in_background_and_is_visible_via_tools(self):
        from tools import agent_tools
        message = agent_tools.delegate_task({"goal": "bütçe durumumu söyle"})
        self.assertIn("arka planda", message)
        job = self.runtime.store.list()[0]
        self.assertTrue(wait_for(lambda: self.runtime.store.get(job["id"])["status"] == "completed"))
        self.assertIn("token", agent_tools.task_status({"job_id": job["id"]}))
        self.assertIn(job["id"], agent_tools.list_tasks({}))
        self.assertGreater(self.runtime.budget.used_today(), 0)

    def test_failed_plan_marks_job_failed_with_reason(self):
        from tools import agent_tools
        self.runtime.llm._backend = lambda *a: ("hiç JSON yok", 10, 5)
        agent_tools.delegate_task({"goal": "imkansız hedef"})
        job = self.runtime.store.list()[0]
        self.assertTrue(wait_for(lambda: self.runtime.store.get(job["id"])["status"] == "failed"))
        self.assertIn("JSON", self.runtime.store.get(job["id"])["error"])

    def test_project_memory_is_scoped_and_untrusted(self):
        from tools import agent_tools
        agent_tools.set_active_project({"name": "leverplay"})
        agent_tools.project_memory_save({"key": "thumbnail stili", "value": "turuncu"})
        self.assertIn("doğrulanmamış", agent_tools.project_memory_search({"query": "thumbnail"}))
        agent_tools.set_active_project({"name": "baska"})
        self.assertIn("yok", agent_tools.project_memory_search({"query": "thumbnail"}))

    def test_pause_and_resume_task_tools_drive_the_orchestrator(self):
        from tools import agent_tools
        gate = threading.Event()
        calls = []

        def slow(name, args, timeout=0):
            calls.append(name)
            gate.wait(3)
            return "token ok"

        two = Plan("g", [Step("budget_status"), Step("budget_status")])

        class Fixed:
            def plan(self, *_a):
                return two

            def replan(self, *_a):
                raise AssertionError

        orch = self.runtime.orchestrator
        orch.run_tool = slow
        orch.planner_factory = lambda _i: Fixed()
        agent_tools.delegate_task({"goal": "iki adım bütçe"})
        job_id = self.runtime.store.list()[0]["id"]
        self.assertTrue(wait_for(lambda: len(calls) == 1))
        self.assertIn("duraklatıldı", agent_tools.pause_task({"job_id": job_id}))
        gate.set()
        time.sleep(0.3)
        self.assertEqual(len(calls), 1)
        self.assertIn("devam", agent_tools.resume_task({"job_id": job_id}))
        self.assertTrue(wait_for(
            lambda: (self.runtime.store.get(job_id) or {}).get("status") == "completed"))
        self.assertEqual(len(calls), 2)
        self.assertTrue(agent_tools.pause_task({"job_id": "yok"}).startswith("Hata"))

    def test_short_goal_is_rejected(self):
        from tools import agent_tools
        self.assertTrue(agent_tools.delegate_task({"goal": "x"}).startswith("Hata"))


if __name__ == "__main__":
    unittest.main()
