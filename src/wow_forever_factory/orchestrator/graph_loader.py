"""Load and validate the declarative SDD orchestration graph."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from wow_forever_factory.orchestrator.pipeline import PHASE_SEQUENCE, PipelinePhase


class GraphLoadError(ValueError):
    """Raised when the orchestration graph is invalid or inconsistent."""


@dataclass(frozen=True, slots=True)
class GraphPhase:
    """Declarative configuration for one SDD phase."""

    phase: PipelinePhase
    agent_id: str | None
    implementation_status: str
    depends_on: tuple[PipelinePhase, ...]
    required_evidence: tuple[str, ...]
    gate_checks: tuple[str, ...]
    description: str


@dataclass(frozen=True, slots=True)
class OrchestratorGraph:
    """Validated immutable representation of the SDD graph."""

    graph_id: str
    version: str
    phases: tuple[GraphPhase, ...]
    tool_statuses: Mapping[str, str]

    def get_phase(self, phase: PipelinePhase) -> GraphPhase:
        """Return the configuration for a phase."""
        for item in self.phases:
            if item.phase == phase:
                return item

        raise GraphLoadError(f"Phase not found in graph: {phase.value}.")


def _load_json_object(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GraphLoadError(f"Could not load {label} from {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise GraphLoadError(f"{label} must contain a JSON object.")

    return cast(dict[str, Any], payload)


def _load_yaml_object(path: Path) -> dict[str, Any]:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise GraphLoadError(f"Could not load YAML graph from {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise GraphLoadError("The YAML graph must contain a mapping at its root.")

    return cast(dict[str, Any], payload)


def _validate_schema(
    payload: Mapping[str, Any],
    schema_path: Path,
) -> None:
    schema = _load_json_object(schema_path, "graph JSON Schema")

    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise GraphLoadError(f"The graph JSON Schema is invalid: {exc.message}") from exc

    validator = Draft202012Validator(schema)
    errors = sorted(
        validator.iter_errors(payload),
        key=lambda error: tuple(str(part) for part in error.absolute_path),
    )

    if errors:
        details: list[str] = []
        for error in errors:
            location = ".".join(str(part) for part in error.absolute_path) or "<root>"
            details.append(f"{location}: {error.message}")

        raise GraphLoadError("The graph does not satisfy its JSON Schema: " + "; ".join(details))


def _load_tool_registry(factory_root: Path) -> Mapping[str, str]:
    """Load registered tools and preserve each implementation status."""
    registry_path = factory_root / "tools" / "registry.json"
    registry = _load_json_object(registry_path, "tool registry")

    if registry.get("policy") != "default_deny":
        raise GraphLoadError("The tool registry must use default_deny policy.")

    raw_tools = registry.get("tools")
    if not isinstance(raw_tools, list):
        raise GraphLoadError("The tool registry must contain a tools array.")

    statuses: dict[str, str] = {}

    for item in raw_tools:
        if not isinstance(item, dict):
            raise GraphLoadError("Every tool registry entry must be an object.")

        name = item.get("name")
        status = item.get("status")

        if not isinstance(name, str) or not name.strip():
            raise GraphLoadError("Every registered tool must have a valid name.")

        if name in statuses:
            raise GraphLoadError(f"Duplicate tool in registry: {name}.")

        if status not in {"implemented", "planned"}:
            raise GraphLoadError(f"Invalid status for tool '{name}': {status}.")

        statuses[name] = status

    return MappingProxyType(statuses)


def _validate_agent_binding(
    *,
    factory_root: Path,
    agent_id: str,
    phase_id: str,
    registered_tools: frozenset[str],
) -> None:
    agent_path = factory_root / "agents" / f"{agent_id}.json"
    contract = _load_json_object(agent_path, f"agent contract '{agent_id}'")

    if contract.get("agent_id") != agent_id:
        raise GraphLoadError(f"Agent contract identity does not match its filename: {agent_id}.")

    phases = contract.get("phases")
    if not isinstance(phases, list) or phase_id not in phases:
        raise GraphLoadError(f"Agent '{agent_id}' is not authorized for phase '{phase_id}'.")

    allowed_tools = contract.get("allowed_tools")
    if not isinstance(allowed_tools, list):
        raise GraphLoadError(f"Agent '{agent_id}' must declare allowed_tools.")

    for tool_name in allowed_tools:
        if not isinstance(tool_name, str) or tool_name not in registered_tools:
            raise GraphLoadError(
                f"Agent '{agent_id}' references an unknown registered tool: {tool_name}."
            )


def load_graph(
    graph_path: Path,
    *,
    schema_path: Path | None = None,
    factory_root: Path | None = None,
) -> OrchestratorGraph:
    """Load a YAML graph and validate schema, phase order, agents, and tools.

    By default, graph.schema.json is expected beside graph.yaml, and the
    FACTORY directory is inferred from the graph's parent directory.
    """
    resolved_graph = graph_path.resolve()
    resolved_schema = (
        schema_path.resolve()
        if schema_path is not None
        else resolved_graph.with_name("graph.schema.json")
    )
    resolved_factory = (
        factory_root.resolve() if factory_root is not None else resolved_graph.parent.parent
    )

    payload = _load_yaml_object(resolved_graph)
    _validate_schema(payload, resolved_schema)

    raw_phases = cast(list[dict[str, Any]], payload["phases"])
    phase_ids = tuple(PipelinePhase(str(item["id"])) for item in raw_phases)

    if phase_ids != PHASE_SEQUENCE:
        expected = [phase.value for phase in PHASE_SEQUENCE]
        actual = [phase.value for phase in phase_ids]
        raise GraphLoadError(
            f"Graph phases must follow the SDD sequence. Expected {expected}; received {actual}."
        )

    tool_statuses = _load_tool_registry(resolved_factory)
    registered_tools = frozenset(tool_statuses)

    parsed_phases: list[GraphPhase] = []

    for index, raw_phase in enumerate(raw_phases):
        phase = PHASE_SEQUENCE[index]

        expected_dependencies = () if index == 0 else (PHASE_SEQUENCE[index - 1],)
        dependencies = tuple(PipelinePhase(str(value)) for value in raw_phase["depends_on"])

        if dependencies != expected_dependencies:
            expected_names = [item.value for item in expected_dependencies]
            actual_names = [item.value for item in dependencies]
            raise GraphLoadError(
                f"Invalid dependencies for phase '{phase.value}'. "
                f"Expected {expected_names}; received {actual_names}."
            )

        raw_agent_id = raw_phase["agent_id"]
        agent_id = str(raw_agent_id) if raw_agent_id is not None else None

        if agent_id is not None:
            _validate_agent_binding(
                factory_root=resolved_factory,
                agent_id=agent_id,
                phase_id=phase.value,
                registered_tools=registered_tools,
            )

        parsed_phases.append(
            GraphPhase(
                phase=phase,
                agent_id=agent_id,
                implementation_status=str(raw_phase["implementation_status"]),
                depends_on=dependencies,
                required_evidence=tuple(str(value) for value in raw_phase["required_evidence"]),
                gate_checks=tuple(str(value) for value in raw_phase["gate_checks"]),
                description=str(raw_phase["description"]),
            )
        )

    return OrchestratorGraph(
        graph_id=str(payload["graph_id"]),
        version=str(payload["version"]),
        phases=tuple(parsed_phases),
        tool_statuses=tool_statuses,
    )
