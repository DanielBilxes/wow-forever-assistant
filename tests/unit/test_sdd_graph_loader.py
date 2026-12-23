"""Tests for the declarative SDD graph loader."""

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from wow_forever_factory.orchestrator.graph_loader import (
    GraphLoadError,
    load_graph,
)
from wow_forever_factory.orchestrator.pipeline import PHASE_SEQUENCE, PipelinePhase

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FACTORY_ROOT = PROJECT_ROOT / "FACTORY"
GRAPH_PATH = FACTORY_ROOT / "orchestrator" / "graph.yaml"
SCHEMA_PATH = FACTORY_ROOT / "orchestrator" / "graph.schema.json"


def _load_modified_graph(
    tmp_path: Path,
    modify: Callable[[dict[str, Any]], None],
) -> Any:
    payload = yaml.safe_load(GRAPH_PATH.read_text(encoding="utf-8"))
    modify(payload)

    modified_path = tmp_path / "graph.yaml"
    modified_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )

    return load_graph(
        modified_path,
        schema_path=SCHEMA_PATH,
        factory_root=FACTORY_ROOT,
    )


def _copy_factory_and_edit_registry(
    tmp_path: Path,
    modify: Callable[[dict[str, Any]], None],
) -> Path:
    factory_copy = tmp_path / "FACTORY"
    shutil.copytree(FACTORY_ROOT, factory_copy)

    registry_path = factory_copy / "tools" / "registry.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    modify(registry)
    registry_path.write_text(json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8")
    return factory_copy


def test_load_graph_returns_all_sdd_phases() -> None:
    graph = load_graph(GRAPH_PATH)

    assert graph.graph_id == "wow-forever-sdd"
    assert graph.version == "1.0.0"
    assert tuple(item.phase for item in graph.phases) == PHASE_SEQUENCE


def test_load_graph_exposes_immutable_tool_statuses() -> None:
    graph = load_graph(GRAPH_PATH)

    assert len(graph.tool_statuses) == 10
    assert graph.tool_statuses["build_index"] == "implemented"
    assert graph.tool_statuses["retrieve"] == "implemented"
    assert graph.tool_statuses["fs_work"] == "implemented"
    assert graph.tool_statuses["run_tests"] == "implemented"
    assert graph.tool_statuses["secret_scan"] == "implemented"
    assert graph.tool_statuses["pii_scan"] == "implemented"
    assert graph.tool_statuses["e2e_browser"] == "implemented"

    with pytest.raises(TypeError):
        cast(Any, graph.tool_statuses)["build_index"] = "planned"


def test_context_phase_references_especificador() -> None:
    graph = load_graph(GRAPH_PATH)

    context = graph.get_phase(PipelinePhase.CONTEXT)

    assert context.agent_id == "especificador"
    assert context.implementation_status == "implemented"
    assert context.depends_on == (PipelinePhase.CLARIFY,)


def test_qa_phase_is_marked_implemented() -> None:
    graph = load_graph(GRAPH_PATH)

    qa = graph.get_phase(PipelinePhase.QA)

    assert qa.agent_id == "verificador"
    assert qa.implementation_status == "implemented"


def test_rejects_invalid_phase_order(tmp_path: Path) -> None:
    def modify(payload: dict[str, Any]) -> None:
        payload["phases"][0], payload["phases"][1] = (
            payload["phases"][1],
            payload["phases"][0],
        )

    with pytest.raises(GraphLoadError, match="SDD sequence"):
        _load_modified_graph(tmp_path, modify)


def test_rejects_invalid_phase_dependencies(tmp_path: Path) -> None:
    def modify(payload: dict[str, Any]) -> None:
        payload["phases"][3]["depends_on"] = []

    with pytest.raises(GraphLoadError, match="dependencies"):
        _load_modified_graph(tmp_path, modify)


def test_rejects_unknown_agent(tmp_path: Path) -> None:
    def modify(payload: dict[str, Any]) -> None:
        payload["phases"][3]["agent_id"] = "agente_inexistente"

    with pytest.raises(GraphLoadError, match="Could not load agent contract"):
        _load_modified_graph(tmp_path, modify)


def test_rejects_agent_not_authorized_for_phase(tmp_path: Path) -> None:
    def modify(payload: dict[str, Any]) -> None:
        payload["phases"][3]["agent_id"] = "asistente"

    with pytest.raises(GraphLoadError, match="not authorized"):
        _load_modified_graph(tmp_path, modify)


def test_rejects_undeclared_graph_properties(tmp_path: Path) -> None:
    def modify(payload: dict[str, Any]) -> None:
        payload["unsafe_handler"] = "arbitrary_execution"

    with pytest.raises(GraphLoadError, match="JSON Schema"):
        _load_modified_graph(tmp_path, modify)


def test_rejects_duplicate_tool_in_registry(tmp_path: Path) -> None:
    def modify(registry: dict[str, Any]) -> None:
        registry["tools"].append(dict(registry["tools"][0]))

    factory_copy = _copy_factory_and_edit_registry(tmp_path, modify)
    with pytest.raises(GraphLoadError, match="Duplicate tool"):
        load_graph(factory_copy / "orchestrator" / "graph.yaml", factory_root=factory_copy)


def test_rejects_invalid_tool_status_in_registry(tmp_path: Path) -> None:
    def modify(registry: dict[str, Any]) -> None:
        registry["tools"][0]["status"] = "deprecated"

    factory_copy = _copy_factory_and_edit_registry(tmp_path, modify)
    with pytest.raises(GraphLoadError, match="Invalid status"):
        load_graph(factory_copy / "orchestrator" / "graph.yaml", factory_root=factory_copy)
