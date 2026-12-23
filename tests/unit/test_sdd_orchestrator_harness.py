"""Integration tests for the SDD pipeline and central Harness."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from wow_forever_factory.harness import (
    BudgetLimits,
    BudgetManager,
    Harness,
    HarnessContext,
    NodeSpec,
    PathResolver,
    TraceWriter,
)
from wow_forever_factory.orchestrator import (
    GateCheck,
    PipelineError,
    PipelineExecutor,
    PipelinePhase,
    create_pipeline,
)


def make_executor(tmp_path: Path) -> PipelineExecutor:
    project_root = tmp_path / "project"
    factory_root = tmp_path / "FACTORY"

    project_root.mkdir()
    factory_root.mkdir()

    harness = Harness(
        paths=PathResolver(
            project_root=project_root,
            factory_root=factory_root,
        ),
        budget=BudgetManager(
            BudgetLimits(
                turns=10,
                tool_calls=10,
                wall_clock_s=60.0,
                cost_usd=1.0,
            )
        ),
        trace=TraceWriter(
            project_root / "TRACE" / "integration.jsonl",
            run_id="RUN-INTEGRATION",
        ),
    )
    return PipelineExecutor(harness)


def passing_gate(
    phase: PipelinePhase,
    result: Any,
    state: Mapping[str, Any],
) -> tuple[tuple[str, ...], tuple[GateCheck, ...]]:
    assert result.ok
    assert state["work_order_id"] == "WO-INTEGRATION-001"

    return (
        (f"trace:{result.trace_seq}",),
        (GateCheck(name=f"{phase.value}_accepted", passed=True),),
    )


def test_executor_runs_node_through_harness_and_advances(
    tmp_path: Path,
) -> None:
    executor = make_executor(tmp_path)
    pipeline = create_pipeline("WO-INTEGRATION-001")

    def handler(
        _ctx: HarnessContext,
        state: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {"work_order_id": state["work_order_id"], "accepted": True}

    result = executor.execute_current_phase(
        pipeline_state=pipeline,
        node=NodeSpec(
            name="especificador",
            phase="intake",
            handler=handler,
        ),
        state={},
        evaluate_gate=passing_gate,
    )

    assert result.advanced
    assert result.harness_result is not None
    assert result.harness_result.ok
    assert result.harness_result.output["accepted"] is True
    assert result.pipeline_state.current_phase == PipelinePhase.SPECIFY
    assert result.pipeline_state.completed_phases == (PipelinePhase.INTAKE,)


def test_executor_does_not_advance_when_harness_fails(
    tmp_path: Path,
) -> None:
    executor = make_executor(tmp_path)
    pipeline = create_pipeline("WO-INTEGRATION-001")

    def failing_handler(
        _ctx: HarnessContext,
        _state: Mapping[str, Any],
    ) -> dict[str, Any]:
        raise RuntimeError("simulated failure")

    result = executor.execute_current_phase(
        pipeline_state=pipeline,
        node=NodeSpec(
            name="intake",
            phase="intake",
            handler=failing_handler,
        ),
        state={},
        evaluate_gate=passing_gate,
    )

    assert not result.advanced
    assert result.harness_result is not None
    assert not result.harness_result.ok
    assert result.pipeline_state == pipeline
    assert result.error_message is not None


def test_executor_does_not_advance_when_gate_fails(
    tmp_path: Path,
) -> None:
    executor = make_executor(tmp_path)
    pipeline = create_pipeline("WO-INTEGRATION-001")

    def handler(
        _ctx: HarnessContext,
        _state: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {"completed": True}

    def failing_gate(
        _phase: PipelinePhase,
        _result: Any,
        _state: Mapping[str, Any],
    ) -> tuple[tuple[str, ...], tuple[GateCheck, ...]]:
        return (
            ("evidence:intake",),
            (GateCheck(name="acceptance", passed=False),),
        )

    result = executor.execute_current_phase(
        pipeline_state=pipeline,
        node=NodeSpec(
            name="intake",
            phase="intake",
            handler=handler,
        ),
        state={},
        evaluate_gate=failing_gate,
    )

    assert not result.advanced
    assert result.pipeline_state == pipeline
    assert "acceptance" in (result.error_message or "")


def test_executor_rejects_node_from_another_phase(
    tmp_path: Path,
) -> None:
    executor = make_executor(tmp_path)
    pipeline = create_pipeline("WO-INTEGRATION-001")

    def handler(
        _ctx: HarnessContext,
        _state: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {}

    with pytest.raises(PipelineError, match="Node phase mismatch"):
        executor.execute_current_phase(
            pipeline_state=pipeline,
            node=NodeSpec(
                name="especificador",
                phase="context",
                handler=handler,
            ),
            state={},
            evaluate_gate=passing_gate,
        )


def test_executor_provides_completed_phases_to_harness(
    tmp_path: Path,
) -> None:
    executor = make_executor(tmp_path)
    pipeline = create_pipeline("WO-INTEGRATION-001")

    def handler(
        _ctx: HarnessContext,
        state: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {
            "completed_phases": state["completed_phases"],
            "work_order_id": state["work_order_id"],
        }

    result = executor.execute_current_phase(
        pipeline_state=pipeline,
        node=NodeSpec(
            name="intake",
            phase="intake",
            handler=handler,
        ),
        state={"input": "test"},
        evaluate_gate=passing_gate,
    )

    assert result.harness_result is not None
    assert result.harness_result.output["completed_phases"] == []
    assert result.harness_result.output["work_order_id"] == "WO-INTEGRATION-001"
