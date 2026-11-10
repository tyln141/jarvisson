"""Dynamic tool system: first-party modules under ``tools/`` export ``TOOLS``.

Each module is imported once at startup; a tool that fails to import is
skipped (and reported), never fatal.  Third-party extensions go through the
skill system (``core/skills.py``), not through this loader.
"""

from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass, field
from typing import Any, Callable

from .tool_registry import ToolRegistry, ToolSpec


@dataclass(frozen=True)
class ToolDef:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict], str]
    risk: str = "write"
    taints: bool = False
    timeout_s: float = 120.0

    @property
    def declaration(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


@dataclass
class DiscoveryReport:
    tools: list[ToolDef] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


def object_schema(properties: dict | None = None, required: list[str] | None = None) -> dict:
    schema: dict[str, Any] = {"type": "OBJECT", "properties": properties or {}}
    if required:
        schema["required"] = required
    return schema


def discover(package_name: str = "tools") -> DiscoveryReport:
    report = DiscoveryReport()
    try:
        package = importlib.import_module(package_name)
    except ImportError as exc:
        report.errors[package_name] = str(exc)
        return report
    seen: set[str] = set()
    for info in pkgutil.iter_modules(package.__path__):
        if info.name.startswith("_"):
            continue
        module_name = f"{package_name}.{info.name}"
        try:
            module = importlib.import_module(module_name)
            for tool in getattr(module, "TOOLS", []):
                if tool.name in seen:
                    raise ValueError(f"yinelenen araç adı: {tool.name}")
                seen.add(tool.name)
                report.tools.append(tool)
        except Exception as exc:
            report.errors[module_name] = f"{type(exc).__name__}: {exc}"
    return report


def register_all(registry: ToolRegistry, tools: list[ToolDef]) -> dict[str, ToolDef]:
    table: dict[str, ToolDef] = {}
    for tool in tools:
        registry.register(
            ToolSpec(
                name=tool.name,
                description=tool.description,
                parameters=tool.parameters,
                risk_level=tool.risk,
                taints_context=tool.taints,
            )
        )
        table[tool.name] = tool
    return table
