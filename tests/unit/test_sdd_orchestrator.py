"""Tests for the deterministic SDD pipeline orchestrator."""

import pytest

from wow_forever_factory.orchestrator import (
    PHASE_SEQUENCE,
    GateCheck,
    GateRejectedError,
    PipelineError,
    PipelinePhase,
    PipelineStatus,
    advance_pipeline,
    create_pipeline,
)


def passing_checks() -> tuple[GateCheck, ...]:
    return (GateCheck(name="review_completed", passed=True),)


def complete_phase(state, phase: PipelinePhase):
    return advance_pipeline(
        state=state,
        phase=phase,
        evidence_refs=(f"evidence:{phase.value}",),
        checks=passing_checks(),
    )


def test_pipeline_starts_at_intake() -> None:
    state = create_pipeline("WO-TEST-001")

    assert state.current_phase == PipelinePhase.INTAKE
    assert state.completed_phases == ()
    assert state.status == PipelineStatus.ACTIVE


def test_pipeline_rejects_empty_work_order_id() -> None:
    with pytest.raises(PipelineError):
        create_pipeline(" ")


def test_pipeline_rejects_skipping_a_phase() -> None:
    state = create_pipeline("WO-TEST-002")

    with pytest.raises(PipelineError, match="Invalid phase transition"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.SPECIFY,
            evidence_refs=("evidence:specify",),
            checks=passing_checks(),
        )


def test_pipeline_rejects_missing_evidence() -> None:
    state = create_pipeline("WO-TEST-003")

    with pytest.raises(GateRejectedError, match="evidence reference"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.INTAKE,
            evidence_refs=(),
            checks=passing_checks(),
        )


def test_pipeline_rejects_failed_gate_check() -> None:
    state = create_pipeline("WO-TEST-004")

    with pytest.raises(GateRejectedError, match="review_completed"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.INTAKE,
            evidence_refs=("evidence:intake",),
            checks=(GateCheck(name="review_completed", passed=False),),
        )


def test_pipeline_rejects_empty_gate_checks() -> None:
    state = create_pipeline("WO-TEST-005")

    with pytest.raises(GateRejectedError, match="at least one gate check"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.INTAKE,
            evidence_refs=("evidence:intake",),
            checks=(),
        )


def test_pipeline_rejects_duplicate_evidence_references() -> None:
    state = create_pipeline("WO-TEST-006")

    with pytest.raises(GateRejectedError, match="must be unique"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.INTAKE,
            evidence_refs=("evidence:intake", "evidence:intake"),
            checks=passing_checks(),
        )


def test_pipeline_records_each_phase_in_order() -> None:
    state = create_pipeline("WO-TEST-007")

    for phase in PHASE_SEQUENCE:
        state = complete_phase(state, phase)

    assert state.completed_phases == PHASE_SEQUENCE
    assert tuple(event.phase for event in state.events) == PHASE_SEQUENCE
    assert state.current_phase is None
    assert state.status == PipelineStatus.COMPLETED


def test_close_cannot_be_reached_before_validate() -> None:
    state = create_pipeline("WO-TEST-008")

    for phase in PHASE_SEQUENCE[:-2]:
        state = complete_phase(state, phase)

    assert state.current_phase == PipelinePhase.VALIDATE

    with pytest.raises(PipelineError, match="Invalid phase transition"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.CLOSE,
            evidence_refs=("evidence:close",),
            checks=passing_checks(),
        )


def test_completed_pipeline_rejects_more_transitions() -> None:
    state = create_pipeline("WO-TEST-009")

    for phase in PHASE_SEQUENCE:
        state = complete_phase(state, phase)

    with pytest.raises(PipelineError, match="already completed"):
        advance_pipeline(
            state=state,
            phase=PipelinePhase.CLOSE,
            evidence_refs=("evidence:extra",),
            checks=passing_checks(),
        )
