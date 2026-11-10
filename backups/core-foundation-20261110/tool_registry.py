"""Central metadata and argument validation for JARVIS tools."""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from typing import Any


class ToolRegistryError(ValueError):
    """Raised when a tool name or argument set is not registered."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    risk_level: str = "read"


def _risk_for(name: str) -> str:
    if name == "shell_run":
        return "high"
    if name in {
        "open_app",
        "add_calendar_event",
        "delete_calendar_event",
        "add_reminder",
        "send_whatsapp_message",
        "save_whatsapp_contact",
        "save_memory",
        "delete_memory",
        "play_media",
    }:
        return "write"
    return "read"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._lock = RLock()

    @classmethod
    def from_declarations(cls, declarations: list[dict[str, Any]]) -> "ToolRegistry":
        registry = cls()
        for declaration in declarations:
            registry.register(
                ToolSpec(
                    name=str(declaration.get("name", "")).strip(),
                    description=str(declaration.get("description", "")),
                    parameters=dict(declaration.get("parameters") or {}),
                    risk_level=_risk_for(str(declaration.get("name", ""))),
                )
            )
        return registry

    def register(self, spec: ToolSpec) -> None:
        if not spec.name:
            raise ToolRegistryError("Araç adı boş olamaz.")
        with self._lock:
            if spec.name in self._tools:
                raise ToolRegistryError(f"Araç zaten kayıtlı: {spec.name}")
            self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        with self._lock:
            try:
                return self._tools[name]
            except KeyError as exc:
                raise ToolRegistryError(f"Kayıtsız araç: {name}") from exc

    def names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._tools))

    def validate(self, name: str, args: dict[str, Any] | None) -> ToolSpec:
        spec = self.get(name)
        values = args or {}
        if not isinstance(values, dict):
            raise ToolRegistryError(f"{name} için araç argümanları nesne olmalı.")

        schema = spec.parameters
        required = schema.get("required") or []
        missing = [key for key in required if key not in values]
        if missing:
            raise ToolRegistryError(
                f"{name} için zorunlu alanlar eksik: {', '.join(missing)}"
            )

        properties = schema.get("properties") or {}
        type_map = {
            "STRING": str,
            "NUMBER": (int, float),
            "BOOLEAN": bool,
            "OBJECT": dict,
            "ARRAY": list,
        }
        for key, value in values.items():
            expected_name = str((properties.get(key) or {}).get("type", ""))
            expected = type_map.get(expected_name)
            if expected is None or value is None:
                continue
            if expected_name == "NUMBER" and isinstance(value, bool):
                raise ToolRegistryError(f"{name}.{key} sayı olmalı.")
            if not isinstance(value, expected):
                raise ToolRegistryError(f"{name}.{key} türü geçersiz.")
        return spec
