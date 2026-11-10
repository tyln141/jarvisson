"""Static parity checks (main.py is not imported: it opens audio devices)."""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN_SOURCE = (ROOT / "main.py").read_text(encoding="utf-8")
PROMPT = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")


def declared_tool_names() -> list[str]:
    tree = ast.parse(MAIN_SOURCE)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "TOOL_DECLARATIONS" for t in node.targets
        ):
            return [
                item.value
                for entry in node.value.elts
                for key, item in zip(entry.keys, entry.values)
                if isinstance(key, ast.Constant) and key.value == "name"
            ]
    raise AssertionError("TOOL_DECLARATIONS not found")


class DispatchParityTests(unittest.TestCase):
    def test_every_declared_tool_has_a_dispatch_branch(self):
        branches = set(re.findall(r'\bname == "([a-z_]+)"', MAIN_SOURCE))
        missing = [name for name in declared_tool_names() if name not in branches]
        self.assertEqual(missing, [])

    def test_every_dispatch_branch_is_a_declared_tool(self):
        branches = set(re.findall(r'\n\s+(?:el)?if name == "([a-z_]+)"', MAIN_SOURCE))
        extra = sorted(branches - set(declared_tool_names()))
        self.assertEqual(extra, [])

    def test_declared_names_are_unique(self):
        names = declared_tool_names()
        self.assertEqual(len(names), len(set(names)))

    def test_prompt_lists_every_declared_tool(self):
        listed = set(re.findall(r"^- ([a-z_]+):", PROMPT, flags=re.MULTILINE))
        missing = [name for name in declared_tool_names() if name not in listed]
        self.assertEqual(missing, [])

    def test_prompt_has_no_stale_platform_references(self):
        self.assertNotIn("Apple Calendar takvimini okur", PROMPT)
        self.assertNotIn('shell_run("ls', PROMPT)

    def test_risk_table_covers_only_declared_tools(self):
        from core.tool_registry import HIGH_TOOLS, READ_TOOLS, TAINTING_TOOLS

        declared = set(declared_tool_names())
        for table in (READ_TOOLS, HIGH_TOOLS, TAINTING_TOOLS):
            self.assertLessEqual(set(table), declared)

    def test_tool_execution_goes_through_the_gateway(self):
        self.assertIn("await self.agent_core.admit_tool(", MAIN_SOURCE)
        self.assertNotIn("self.agent_core.begin_tool(", MAIN_SOURCE)


if __name__ == "__main__":
    unittest.main()
