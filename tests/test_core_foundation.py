import asyncio
import threading
import unittest

from core.task_manager import TaskManager
from core.tool_gateway import ToolGateway, ToolGatewayError
from core.tool_registry import ToolRegistry, ToolRegistryError


class CoreFoundationTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry.from_declarations(
            [
                {
                    "name": "demo",
                    "description": "test",
                    "parameters": {
                        "type": "OBJECT",
                        "properties": {"message": {"type": "STRING"}},
                        "required": ["message"],
                    },
                }
            ]
        )
        self.tasks = TaskManager()
        self.shutdown = threading.Event()
        self.gateway = ToolGateway(self.registry, self.tasks, self.shutdown)

    def test_registry_validates_required_fields_and_types(self):
        self.registry.validate("demo", {"message": "ok"})
        with self.assertRaises(ToolRegistryError):
            self.registry.validate("demo", {})
        with self.assertRaises(ToolRegistryError):
            self.registry.validate("demo", {"message": 42})

    def test_task_args_are_redacted(self):
        task_id = self.tasks.start("demo", {"api_key": "test-secret", "message": "ok"})
        record = self.tasks.snapshot()[0]
        self.assertEqual(record["task_id"], task_id)
        self.assertEqual(record["args"]["api_key"], "[REDACTED]")
        self.assertEqual(record["args"]["message"], "ok")

    def test_gateway_blocks_new_tools_after_shutdown(self):
        self.shutdown.set()
        with self.assertRaises(ToolGatewayError):
            asyncio.run(self.gateway.admit("demo", {"message": "ok"}))
        self.assertEqual(self.tasks.snapshot(), [])


if __name__ == "__main__":
    unittest.main()
