"""Deterministic orchestration for the ten SDD pipeline phases."""

from dataclasses import dataclass
from enum import StrEnum


class PipelinePhase(StrEnum):
    INTAKE = "intake"
    SPECIFY = "specify"
    CLARIFY = "clarify"
    CONTEXT = "context"
    PLAN = "plan"
    TASKS = "tasks"
    IMPLEMENT = "implement"
    QA = "qa"
    VALIDATE = "validate"
    CLOSE = "close"


PHASE_SEQUENCE: tuple[PipelinePhase, ...] = (
    PipelinePhase.INTAKE,
    PipelinePhase.SPECIFY,
    PipelinePhase.CLARIFY,
    PipelinePhase.CONTEXT,
    PipelinePhase.PLAN,
    PipelinePhase.TASKS,
    PipelinePhase.IMPLEMENT,
    PipelinePhase.QA,
    PipelinePhase.VALIDATE,
    PipelinePhase.CLOSE,
)


class PipelineStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"


class PipelineError(ValueError):
    """Raised when a pipeline transition is invalid."""


class GateRejectedError(PipelineError):
    """Raised when a phase gate does not pass."""


@dataclass(frozen=True, slots=True)
class GateCheck:
    """One explicit condition evaluated by a phase gate."""

    name: str
    passed: bool
    detail: str = ""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise PipelineError("Gate check name cannot be empty.")


@dataclass(frozen=True, slots=True)
class PipelineEvent:
    """Auditable record of a completed phase."""

    phase: PipelinePhase
    evidence_refs: tuple[str, ...]
    checks: tuple[GateCheck, ...]


@dataclass(frozen=True, slots=True)
class PipelineState:
    """Immutable state of one SDD pipeline execution."""

    work_order_id: str
    completed_phases: tuple[PipelinePhase, ...] = ()
    events: tuple[PipelineEvent, ...] = ()
    status: PipelineStatus = PipelineStatus.ACTIVE

    def __post_init__(self) -> None:
        if not self.work_order_id.strip():
            raise PipelineError("work_order_id cannot be empty.")

        expected = PHASE_SEQUENCE[: len(self.completed_phases)]
        if self.completed_phases != expected:
            raise PipelineError("Completed phases must follow the SDD sequence.")

        if len(self.events) != len(self.completed_phases):
            raise PipelineError("Each completed phase must have one event.")

        event_phases = tuple(event.phase for event in self.events)
        if event_phases != self.completed_phases:
            raise PipelineError("Pipeline events do not match completed phases.")

        is_complete = len(self.completed_phases) == len(PHASE_SEQUENCE)
        expected_status = PipelineStatus.COMPLETED if is_complete else PipelineStatus.ACTIVE
        if self.status != expected_status:
            raise PipelineError("Pipeline status does not match its phase state.")

    @property
    def current_phase(self) -> PipelinePhase | None:
        """Return the next phase, or None when the pipeline is complete."""
        if self.status == PipelineStatus.COMPLETED:
            return None
        return PHASE_SEQUENCE[len(self.completed_phases)]


def create_pipeline(work_order_id: str) -> PipelineState:
    """Create a new pipeline at the intake phase."""
    if not work_order_id.strip():
        raise PipelineError("work_order_id cannot be empty.")

    return PipelineState(work_order_id=work_order_id)


def advance_pipeline(
    state: PipelineState,
    phase: PipelinePhase,
    evidence_refs: tuple[str, ...],
    checks: tuple[GateCheck, ...],
) -> PipelineState:
    """Complete the current phase only when its evidence and gate pass.

    This function controls phase order and records gate results. It does not
    execute agents, evaluate domain-specific criteria, or invoke the harness.
    Those integrations are intentionally handled by later components.
    """
    if state.status == PipelineStatus.COMPLETED:
        raise PipelineError("Pipeline is already completed.")

    if phase != state.current_phase:
        expected = state.current_phase
        raise PipelineError(f"Invalid phase transition: expected {expected}, received {phase}.")

    if not evidence_refs:
        raise GateRejectedError("A phase requires at least one evidence reference.")

    normalized_refs = tuple(ref.strip() for ref in evidence_refs)
    if any(not ref for ref in normalized_refs):
        raise GateRejectedError("Evidence references cannot be empty.")

    if len(set(normalized_refs)) != len(normalized_refs):
        raise GateRejectedError("Evidence references must be unique.")

    if not checks:
        raise GateRejectedError("A phase requires at least one gate check.")

    check_names = tuple(check.name.strip() for check in checks)
    if len(set(check_names)) != len(check_names):
        raise GateRejectedError("Gate check names must be unique.")

    failed_checks = tuple(check.name for check in checks if not check.passed)
    if failed_checks:
        failed = ", ".join(failed_checks)
        raise GateRejectedError(f"Phase gate rejected: {failed}.")

    event = PipelineEvent(
        phase=phase,
        evidence_refs=normalized_refs,
        checks=checks,
    )
    completed = (*state.completed_phases, phase)
    status = (
        PipelineStatus.COMPLETED if len(completed) == len(PHASE_SEQUENCE) else PipelineStatus.ACTIVE
    )

    return PipelineState(
        work_order_id=state.work_order_id,
        completed_phases=completed,
        events=(*state.events, event),
        status=status,
    )
