"""Central metadata and argument validation for JARVIS tools."""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from typing import Any


class ToolRegistryError(ValueError):
    """Raised when a tool name or argument set is not registered."""


MAX_STRING_LENGTH = 8000


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    risk_level: str = "write"
    # True when the tool returns content from an untrusted source (screen,
    # web, third-party text). The gateway then requires approval for write
    # actions until the next user turn.
    taints_context: bool = False


# Explicit allowlists. Anything not listed is "write" (fail-closed).
READ_TOOLS = frozenset(
    {
        "sys_info",
        "hardware_inventory",
        "get_weather",
        "get_calendar_events",
        "get_reminders",
        "get_youtube_channel_report",
        "analyze_screen",
        "list_project_files",
        "analyze_project",
    }
)
HIGH_TOOLS: frozenset[str] = frozenset()  # shell_run is allowlisted read-only diagnostics
TAINTING_TOOLS = frozenset({"analyze_screen", "get_youtube_channel_report"})


def _risk_for(name: str) -> str:
    if name in HIGH_TOOLS:
        return "high"
    if name in READ_TOOLS:
        return "read"
    return "write"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._lock = RLock()

    @classmethod
    def from_declarations(cls, declarations: list[dict[str, Any]]) -> "ToolRegistry":
        registry = cls()
        for declaration in declarations:
            name = str(declaration.get("name", "")).strip()
            registry.register(
                ToolSpec(
                    name=name,
                    description=str(declaration.get("description", "")),
                    parameters=dict(declaration.get("parameters") or {}),
                    risk_level=_risk_for(name),
                    taints_context=name in TAINTING_TOOLS,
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

    def coerce_args(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        """Normalize model output: drop undeclared keys, coerce "true"/"5" strings."""
        spec = self.get(name)
        values = args or {}
        if not isinstance(values, dict):
            raise ToolRegistryError(f"{name} için araç argümanları nesne olmalı.")
        properties = spec.parameters.get("properties") or {}
        clean: dict[str, Any] = {}
        for key, value in values.items():
            if key not in properties:
                continue
            expected = str((properties.get(key) or {}).get("type", ""))
            if expected == "BOOLEAN" and isinstance(value, str):
                lowered = value.strip().lower()
                if lowered in {"true", "1", "yes", "evet"}:
                    value = True
                elif lowered in {"false", "0", "no", "hayir", "hayır"}:
                    value = False
            elif expected == "NUMBER" and isinstance(value, str):
                try:
                    number = float(value.strip())
                    value = int(number) if number.is_integer() else number
                except ValueError:
                    pass
            clean[key] = value
        return clean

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
            if isinstance(value, str) and len(value) > MAX_STRING_LENGTH:
                raise ToolRegistryError(f"{name}.{key} çok uzun (en fazla {MAX_STRING_LENGTH}).")
            expected_name = str((properties.get(key) or {}).get("type", ""))
            expected = type_map.get(expected_name)
            if expected is None or value is None:
                continue
            if expected_name == "NUMBER" and isinstance(value, bool):
                raise ToolRegistryError(f"{name}.{key} sayı olmalı.")
            if not isinstance(value, expected):
                raise ToolRegistryError(f"{name}.{key} türü geçersiz.")
        return spec
