"""Execution adapter connecting the SDD pipeline to the central Harness."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from wow_forever_factory.harness import Harness, HarnessResult, NodeSpec
from wow_forever_factory.orchestrator.graph_loader import OrchestratorGraph
from wow_forever_factory.orchestrator.pipeline import (
    GateCheck,
    PipelineError,
    PipelinePhase,
    PipelineState,
    advance_pipeline,
)

GateEvaluator = Callable[
    [PipelinePhase, HarnessResult, Mapping[str, Any]],
    tuple[tuple[str, ...], tuple[GateCheck, ...]],
]


@dataclass(frozen=True, slots=True)
class PipelineExecutionResult:
    """Result of executing one SDD phase through the Harness."""

    pipeline_state: PipelineState
    harness_result: HarnessResult | None
    advanced: bool
    error_message: str | None = None


class PipelineExecutor:
    """Execute one current pipeline phase through the central Harness.

    The executor does not create agents, register tools, or decide whether
    domain-specific acceptance criteria have passed. When an OrchestratorGraph
    is provided, it verifies before running the Harness that the node's
    effective tools are registered and implemented.
    """

    def __init__(self, harness: Harness, *, graph: OrchestratorGraph | None = None) -> None:
        self._harness = harness
        self._graph = graph

    def _validate_node_tools(self, phase: PipelinePhase, node: NodeSpec) -> str | None:
        if self._graph is None:
            return None

        effective_tools = set(node.allowed_tools)
        if node.skill_allowed_tools is not None:
            effective_tools &= set(node.skill_allowed_tools)

        unknown_tools = sorted(
            tool for tool in effective_tools if tool not in self._graph.tool_statuses
        )
        if unknown_tools:
            names = ", ".join(unknown_tools)
            return f"Unknown registered tool(s) for phase '{phase.value}': {names}."

        planned_tools = sorted(
            tool for tool in effective_tools if self._graph.tool_statuses[tool] == "planned"
        )
        if planned_tools:
            names = ", ".join(planned_tools)
            return f"Planned tool(s) not implemented for phase '{phase.value}': {names}."

        return None

    def execute_current_phase(
        self,
        *,
        pipeline_state: PipelineState,
        node: NodeSpec,
        state: Mapping[str, Any],
        evaluate_gate: GateEvaluator,
    ) -> PipelineExecutionResult:
        """Execute the current phase and advance only after its gate passes."""

        phase = pipeline_state.current_phase
        if phase is None:
            raise PipelineError("Pipeline is already completed.")

        if node.phase != phase.value:
            raise PipelineError(
                f"Node phase mismatch: expected {phase.value}, received {node.phase}."
            )

        tool_error = self._validate_node_tools(phase, node)
        if tool_error is not None:
            return PipelineExecutionResult(
                pipeline_state=pipeline_state,
                harness_result=None,
                advanced=False,
                error_message=tool_error,
            )

        execution_state = dict(state)
        execution_state["work_order_id"] = pipeline_state.work_order_id
        execution_state["completed_phases"] = [
            completed.value for completed in pipeline_state.completed_phases
        ]

        harness_result = self._harness.run(node, execution_state)

        if not harness_result.ok:
            return PipelineExecutionResult(
                pipeline_state=pipeline_state,
                harness_result=harness_result,
                advanced=False,
                error_message=(
                    harness_result.error_message
                    or harness_result.error_code
                    or harness_result.status
                ),
            )

        try:
            evidence_refs, checks = evaluate_gate(
                phase,
                harness_result,
                execution_state,
            )
            next_state = advance_pipeline(
                state=pipeline_state,
                phase=phase,
                evidence_refs=evidence_refs,
                checks=checks,
            )
        except Exception as exc:
            return PipelineExecutionResult(
                pipeline_state=pipeline_state,
                harness_result=harness_result,
                advanced=False,
                error_message=f"{type(exc).__name__}: {exc}",
            )

        return PipelineExecutionResult(
            pipeline_state=next_state,
            harness_result=harness_result,
            advanced=True,
        )
