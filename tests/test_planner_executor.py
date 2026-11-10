import json
import unittest

from core.executor import Executor
from core.planner import Plan, PlanError, Planner, Step
from core.results import classify_error, is_failure
from core.tool_registry import ToolRegistry


def registry():
    text = {"type": "STRING"}
    decls = [
        {"name": "sys_info", "description": "Sistem bilgisi. Uzun.", "parameters": {"type": "OBJECT", "properties": {"query": text}, "required": ["query"]}},
        {"name": "open_app", "description": "Uygulama açar.", "parameters": {"type": "OBJECT", "properties": {"app_name": text}, "required": ["app_name"]}},
        {"name": "delegate_task", "description": "x", "parameters": {"type": "OBJECT", "properties": {"goal": text}}},
    ]
    return ToolRegistry.from_declarations(decls)


def llm_returning(*payloads):
    queue = list(payloads)
    prompts = []

    def llm(prompt):
        prompts.append(prompt)
        return queue.pop(0)

    llm.prompts = prompts
    return llm


class PlannerTests(unittest.TestCase):
    def test_valid_plan_with_markdown_fence(self):
        raw = '```json\n{"steps":[{"tool":"sys_info","args":{"query":"cpu"},"expect":"cpu"}]}\n```'
        plan = Planner(registry(), llm_returning(raw)).plan("cpu bak")
        self.assertEqual(plan.steps[0].tool, "sys_info")
        self.assertEqual(plan.steps[0].expect, "cpu")

    def test_unknown_tool_bad_args_and_recursion_are_rejected(self):
        for steps in (
            [{"tool": "format_disk", "args": {}}],
            [{"tool": "open_app", "args": {}}],
            [{"tool": "delegate_task", "args": {"goal": "x"}}],
            [{"tool": "sys_info", "args": {"query": "cpu"}}] * 20,
        ):
            with self.subTest(steps=steps[:1]):
                with self.assertRaises(PlanError):
                    Planner(registry(), llm_returning(json.dumps({"steps": steps}))).plan("g")

    def test_non_json_is_a_plan_error(self):
        with self.assertRaises(PlanError):
            Planner(registry(), llm_returning("üzgünüm yapamam")).plan("g")

    def test_prompt_lists_tools_but_not_delegate(self):
        llm = llm_returning('{"steps":[{"tool":"sys_info","args":{"query":"x"}}]}')
        Planner(registry(), llm).plan("g")
        self.assertIn("sys_info", llm.prompts[0])
        self.assertNotIn("delegate_task", llm.prompts[0])


class ExecutorTests(unittest.TestCase):
    def make(self, outputs, planner=None, idempotent=True, sleeps=None):
        calls = []

        def run_tool(tool, args):
            calls.append((tool, dict(args)))
            out = outputs.pop(0)
            return out(tool, args) if callable(out) else out

        executor = Executor(run_tool, planner=planner, is_idempotent=lambda _t: idempotent,
                            sleep=(sleeps.append if sleeps is not None else (lambda s: None)))
        return executor, calls

    def test_success_path(self):
        executor, calls = self.make(["a", "b"])
        result = executor.run(Plan("g", [Step("sys_info", {"query": "1"}), Step("sys_info", {"query": "2"})]))
        self.assertTrue(result.ok)
        self.assertEqual(len(calls), 2)

    def test_transient_error_is_retried_with_backoff_for_idempotent_tools(self):
        sleeps = []
        executor, calls = self.make(["Hata: zaman aşımı", "Hata: 503 unavailable", "tamam"], sleeps=sleeps)
        result = executor.run(Plan("g", [Step("sys_info", {"query": "x"})]))
        self.assertTrue(result.ok)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleeps, [0.5, 1.0])

    def test_side_effect_tools_are_never_auto_retried(self):
        executor, calls = self.make(["Hata: zaman aşımı", "tamam"], idempotent=False)
        result = executor.run(Plan("g", [Step("open_app", {"app_name": "x"})]))
        self.assertFalse(result.ok)
        self.assertEqual(len(calls), 1)

    def test_retry_budget_is_bounded(self):
        executor, calls = self.make(["Hata: timeout"] * 10)
        self.assertFalse(executor.run(Plan("g", [Step("sys_info", {"query": "x"})])).ok)
        self.assertEqual(len(calls), 3)  # 1 + 2 retries

    def test_denied_is_never_retried_or_replanned(self):
        planner = Planner(registry(), llm_returning())  # would raise if asked
        executor, calls = self.make(["Güvenlik: Kullanıcı onaylamadı"], planner=planner)
        result = executor.run(Plan("g", [Step("open_app", {"app_name": "x"})]))
        self.assertFalse(result.ok)
        self.assertEqual((len(calls), result.replans), (1, 0))

    def test_bad_input_triggers_exactly_one_replan(self):
        revised = '{"steps":[{"tool":"sys_info","args":{"query":"ram"}}]}'
        planner = Planner(registry(), llm_returning(revised))
        executor, calls = self.make(["Hata: geçersiz argüman", "ram ok"], planner=planner)
        result = executor.run(Plan("g", [Step("sys_info", {"query": "???"})]))
        self.assertTrue(result.ok)
        self.assertEqual(result.replans, 1)
        self.assertEqual(calls[1][1], {"query": "ram"})

    def test_second_bad_input_stops_instead_of_looping(self):
        revised = '{"steps":[{"tool":"sys_info","args":{"query":"ram"}}]}'
        planner = Planner(registry(), llm_returning(revised, revised))
        executor, calls = self.make(["Hata: geçersiz", "Hata: geçersiz"], planner=planner)
        result = executor.run(Plan("g", [Step("sys_info", {"query": "?"})]))
        self.assertFalse(result.ok)
        self.assertEqual(len(calls), 2)

    def test_unmet_expectation_counts_as_failure(self):
        executor, _ = self.make(["alakasız çıktı"])
        result = executor.run(Plan("g", [Step("sys_info", {"query": "x"}, expect="cpu")]))
        self.assertFalse(result.ok)

    def test_stop_signal_halts_between_steps(self):
        stop = {"v": False}
        executor, calls = self.make([lambda t, a: stop.update(v=True) or "bir", "iki"])
        result = executor.run(Plan("g", [Step("sys_info", {"query": "1"}), Step("sys_info", {"query": "2"})]),
                              should_stop=lambda: stop["v"])
        self.assertFalse(result.ok)
        self.assertEqual(len(calls), 1)


class ResultClassificationTests(unittest.TestCase):
    def test_failure_detection(self):
        for text in ("Hata: x", "'X' açılamadı: y", "Güvenlik: engellendi", "Kullanıcı onaylamadı"):
            self.assertTrue(is_failure(text), text)
        for text in ("", "Spotify açıldı.", "İstanbul için hava durumu: 12 derece"):
            self.assertFalse(is_failure(text), text)

    def test_error_kinds(self):
        self.assertEqual(classify_error("Kullanıcı onaylamadı"), "denied")
        self.assertEqual(classify_error("Komut zaman aşımına uğradı"), "transient")
        self.assertEqual(classify_error("zorunlu alanlar eksik: x"), "bad_input")
        self.assertEqual(classify_error("bilinmeyen patlama"), "fatal")


if __name__ == "__main__":
    unittest.main()
