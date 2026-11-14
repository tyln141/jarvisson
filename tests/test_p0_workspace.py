"""P0-2: workspace_add risk, broad-folder confirmation, audited HUD binding.

Offline: temp directories and temp audit directory only.
"""

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.agent_core import AgentCore
from core.audit import AuditLog
from core.policy import PolicyEngine
from core.tool_registry import ToolRegistry, ToolSpec
from engines.system.files import Workspace
from hud.viewmodel import HudViewModel
from tests.test_hud import make_runtime


def _spec(name="workspace_add", risk="write"):
    return ToolSpec(
        name,
        "",
        {"type": "OBJECT", "properties": {"path": {"type": "STRING"}}},
        risk_level=risk,
    )


class WorkspaceRiskTests(unittest.TestCase):
    def test_workspace_add_is_write_not_high_but_destructive_tools_stay_high(self):
        from tools import system_tools as T

        specs = {t.name: t for t in T.TOOLS}
        self.assertEqual(specs["workspace_add"].risk, "write")
        for name in ("file_trash", "close_window"):
            self.assertEqual(specs[name].risk, "high", name)

    def test_ordinary_project_folder_is_allowed_without_a_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            decision = PolicyEngine().evaluate(_spec(), {"path": tmp})
        self.assertEqual(decision.action, "allow")

    def test_home_folder_and_its_parents_still_ask(self):
        home = Path.home()
        for path in (home, home.parent):
            decision = PolicyEngine().evaluate(_spec(), {"path": str(path)})
            self.assertEqual(decision.action, "confirm", str(path))

    def test_subfolder_of_home_is_not_broad(self):
        decision = PolicyEngine().evaluate(
            _spec(), {"path": str(Path.home() / "Documents" / "proje")}
        )
        self.assertEqual(decision.action, "allow")

    def test_tainted_context_still_forces_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            decision = PolicyEngine().evaluate(_spec(), {"path": tmp}, tainted=True)
        self.assertEqual(decision.action, "confirm")

    def test_guards_are_unchanged(self):
        ws = Workspace(lambda: [], lambda *_: None)
        for bad in ("C:\\", "C:\\Windows", "C:\\Users\\x\\AppData\\Roaming"):
            with self.assertRaises(ValueError, msg=bad):
                ws.add_root(bad)


class HudBindingAuditTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        base = Path(self.dir.name)
        # The guard refuses AppData (system temp lives there): project goes here.
        self.projects_dir = tempfile.TemporaryDirectory(
            dir=Path(__file__).resolve().parent
        )
        self.addCleanup(self.projects_dir.cleanup)
        self.project = Path(self.projects_dir.name) / "proje"
        self.project.mkdir()
        self.audit_dir = base / "audit"
        self.roots: list[str] = []
        self.ws = Workspace(lambda: list(self.roots), self._store)
        self.core = AgentCore(
            ToolRegistry(), threading.Event(), audit=AuditLog(self.audit_dir)
        )
        self.runtime = make_runtime(str(base / "rt"))
        self.addCleanup(self.runtime.close)
        self.vm = HudViewModel(
            self.runtime, SimpleNamespace(), self.ws, agent_core=self.core
        )

    def _store(self, roots):
        self.roots[:] = roots

    def events(self):
        rows = []
        for file in self.audit_dir.glob("audit-*.jsonl"):
            rows += [
                json.loads(line)
                for line in file.read_text(encoding="utf-8").splitlines()
            ]
        return rows

    def test_connecting_a_folder_from_the_hud_is_audited(self):
        ok, _ = self.vm.connect_workspace(str(self.project))
        self.assertTrue(ok)
        rows = [r for r in self.events() if r["event"] == "user_action"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tool"], "workspace_add")
        self.assertTrue(rows[0]["ok"])
        self.assertEqual(rows[0]["source"], "hud")

    def test_refused_folder_is_audited_as_failure_and_guard_still_applies(self):
        ok, _ = self.vm.connect_workspace("C:\\")
        self.assertFalse(ok)
        rows = [r for r in self.events() if r["event"] == "user_action"]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["ok"])
        self.assertEqual(self.roots, [])

    def test_viewmodel_without_agent_core_still_connects(self):
        vm = HudViewModel(self.runtime, SimpleNamespace(), self.ws)
        ok, _ = vm.connect_workspace(str(self.project))
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
