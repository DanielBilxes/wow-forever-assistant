"""Pre-spend budget enforcement and resumable exhaustion handoffs."""

import math
from dataclasses import dataclass

_FLOAT_TOLERANCE = 1e-9


def _validate_non_negative_int(value: int, name: str) -> None:
    if isinstance(value, bool) or value < 0:
        raise ValueError(f"'{name}' debe ser un entero >= 0.")


def _validate_non_negative_float(value: float, name: str) -> None:
    if isinstance(value, bool) or not math.isfinite(value) or value < 0:
        raise ValueError(f"'{name}' debe ser un número finito >= 0.")


@dataclass(frozen=True)
class BudgetLimits:
    """Hard per-run limits sourced from the work order or budgets manifest."""

    turns: int
    tool_calls: int
    wall_clock_s: float
    cost_usd: float | None

    def __post_init__(self) -> None:
        _validate_non_negative_int(self.turns, "turns")
        _validate_non_negative_int(self.tool_calls, "tool_calls")
        _validate_non_negative_float(self.wall_clock_s, "wall_clock_s")
        if self.cost_usd is not None:
            _validate_non_negative_float(self.cost_usd, "cost_usd")

    def to_dict(self) -> dict[str, int | float | None]:
        """Serialize limits into JSON-ready primitives."""
        return {
            "turns": self.turns,
            "tool_calls": self.tool_calls,
            "wall_clock_s": self.wall_clock_s,
            "cost_usd": self.cost_usd,
        }


@dataclass(frozen=True)
class BudgetUsage:
    """Accumulated consumption and token cache accounting for a run."""

    turns: int = 0
    tool_calls: int = 0
    wall_clock_s: float = 0.0
    cost_usd: float = 0.0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0

    def __post_init__(self) -> None:
        _validate_non_negative_int(self.turns, "turns")
        _validate_non_negative_int(self.tool_calls, "tool_calls")
        _validate_non_negative_float(self.wall_clock_s, "wall_clock_s")
        _validate_non_negative_float(self.cost_usd, "cost_usd")
        _validate_non_negative_int(self.prompt_tokens, "prompt_tokens")
        _validate_non_negative_int(self.cached_tokens, "cached_tokens")
        _validate_non_negative_int(self.completion_tokens, "completion_tokens")
        if self.cached_tokens > self.prompt_tokens:
            raise ValueError("'cached_tokens' no puede superar a 'prompt_tokens'.")

    @property
    def cache_hit_ratio(self) -> float:
        """Return cached prompt token ratio in [0.0, 1.0]."""
        if self.prompt_tokens == 0:
            return 0.0
        return self.cached_tokens / self.prompt_tokens

    def to_dict(self) -> dict[str, int | float]:
        """Serialize usage counters and cache hit ratio into primitives."""
        return {
            "turns": self.turns,
            "tool_calls": self.tool_calls,
            "wall_clock_s": self.wall_clock_s,
            "cost_usd": self.cost_usd,
            "prompt_tokens": self.prompt_tokens,
            "cached_tokens": self.cached_tokens,
            "completion_tokens": self.completion_tokens,
            "cache_hit_ratio": self.cache_hit_ratio,
        }


@dataclass(frozen=True)
class BudgetCheckResult:
    """Structured pre-spend verification result returned without raising."""

    allowed: bool
    exceeded_field: str | None = None
    final_status: str | None = None
    error_code: str | None = None
    partial_output_required: bool = False
    resumable: bool = False
    message: str = ""
    suggestion: str | None = None


@dataclass(frozen=True)
class ExhaustionHandoff:
    """Resumable partial-delivery handoff emitted when a budget is hit."""

    status: str
    output_complete: bool
    resumable: bool
    blocked_phase: str
    completed_phases: tuple[str, ...]
    blockers: tuple[str, ...]
    exceeded_field: str | None
    usage: BudgetUsage
    limits: BudgetLimits

    def to_dict(self) -> dict[str, object]:
        """Serialize handoff data for trace or handoff artifacts."""
        return {
            "status": self.status,
            "output_complete": self.output_complete,
            "resumable": self.resumable,
            "blocked_phase": self.blocked_phase,
            "completed_phases": list(self.completed_phases),
            "blockers": list(self.blockers),
            "exceeded_field": self.exceeded_field,
            "usage": self.usage.to_dict(),
            "limits": self.limits.to_dict(),
        }


class BudgetManager:
    """Check limits prior to spending and track accumulated run usage."""

    def __init__(
        self,
        limits: BudgetLimits,
        initial_usage: BudgetUsage | None = None,
    ) -> None:
        self._limits = limits
        self._usage = initial_usage if initial_usage is not None else BudgetUsage()

    @property
    def limits(self) -> BudgetLimits:
        """Return configured hard budget limits."""
        return self._limits

    @property
    def usage(self) -> BudgetUsage:
        """Return immutable snapshot of current usage."""
        return self._usage

    def remaining(self) -> dict[str, int | float | None]:
        """Return remaining budget per dimension."""
        rem_cost: float | None = None
        if self._limits.cost_usd is not None:
            rem_cost = max(0.0, self._limits.cost_usd - self._usage.cost_usd)
        return {
            "turns": max(0, self._limits.turns - self._usage.turns),
            "tool_calls": max(0, self._limits.tool_calls - self._usage.tool_calls),
            "wall_clock_s": max(0.0, self._limits.wall_clock_s - self._usage.wall_clock_s),
            "cost_usd": rem_cost,
        }

    def check_before_spend(
        self,
        *,
        turns: int = 0,
        tool_calls: int = 0,
        wall_clock_s: float = 0.0,
        cost_usd: float = 0.0,
    ) -> BudgetCheckResult:
        """Verify whether an upcoming step fits within remaining limits."""
        try:
            _validate_non_negative_int(turns, "turns")
            _validate_non_negative_int(tool_calls, "tool_calls")
            _validate_non_negative_float(wall_clock_s, "wall_clock_s")
            _validate_non_negative_float(cost_usd, "cost_usd")
        except ValueError as exc:
            return BudgetCheckResult(
                allowed=False,
                error_code="invalid_budget_delta",
                message=str(exc),
                suggestion="Envía incrementos finitos y no negativos.",
            )

        if self._limits.cost_usd is None:
            return BudgetCheckResult(
                allowed=False,
                exceeded_field="cost_usd",
                final_status="needs_user_input",
                error_code="budget_not_configured",
                partial_output_required=False,
                resumable=True,
                message="budget.run.cost_usd no está definido (null).",
                suggestion="Define un tope numérico en budget.run.cost_usd antes de ejecutar.",
            )

        if self._usage.turns + turns > self._limits.turns:
            return self._exhausted("turns", self._usage.turns + turns, self._limits.turns)
        if self._usage.tool_calls + tool_calls > self._limits.tool_calls:
            return self._exhausted(
                "tool_calls",
                self._usage.tool_calls + tool_calls,
                self._limits.tool_calls,
            )
        if self._usage.wall_clock_s + wall_clock_s > self._limits.wall_clock_s + _FLOAT_TOLERANCE:
            return self._exhausted(
                "wall_clock_s",
                self._usage.wall_clock_s + wall_clock_s,
                self._limits.wall_clock_s,
            )
        if self._usage.cost_usd + cost_usd > self._limits.cost_usd + _FLOAT_TOLERANCE:
            return self._exhausted(
                "cost_usd",
                self._usage.cost_usd + cost_usd,
                self._limits.cost_usd,
            )

        return BudgetCheckResult(allowed=True)

    def record_spend(
        self,
        *,
        turns: int = 0,
        tool_calls: int = 0,
        wall_clock_s: float = 0.0,
        cost_usd: float = 0.0,
        prompt_tokens: int = 0,
        cached_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> BudgetUsage:
        """Accumulate actual consumption after a step completes."""
        _validate_non_negative_int(turns, "turns")
        _validate_non_negative_int(tool_calls, "tool_calls")
        _validate_non_negative_float(wall_clock_s, "wall_clock_s")
        _validate_non_negative_float(cost_usd, "cost_usd")
        _validate_non_negative_int(prompt_tokens, "prompt_tokens")
        _validate_non_negative_int(cached_tokens, "cached_tokens")
        _validate_non_negative_int(completion_tokens, "completion_tokens")

        self._usage = BudgetUsage(
            turns=self._usage.turns + turns,
            tool_calls=self._usage.tool_calls + tool_calls,
            wall_clock_s=self._usage.wall_clock_s + wall_clock_s,
            cost_usd=self._usage.cost_usd + cost_usd,
            prompt_tokens=self._usage.prompt_tokens + prompt_tokens,
            cached_tokens=self._usage.cached_tokens + cached_tokens,
            completion_tokens=self._usage.completion_tokens + completion_tokens,
        )
        return self._usage

    def build_exhaustion_handoff(
        self,
        *,
        check: BudgetCheckResult,
        blocked_phase: str,
        completed_phases: tuple[str, ...],
        blockers: tuple[str, ...],
    ) -> ExhaustionHandoff:
        """Build a resumable partial handoff descriptor for budget exhaustion."""
        return ExhaustionHandoff(
            status=check.final_status or "error.budget",
            output_complete=False,
            resumable=True,
            blocked_phase=blocked_phase,
            completed_phases=completed_phases,
            blockers=blockers,
            exceeded_field=check.exceeded_field,
            usage=self._usage,
            limits=self._limits,
        )

    def _exhausted(
        self,
        field: str,
        projected: int | float,
        limit: int | float,
    ) -> BudgetCheckResult:
        return BudgetCheckResult(
            allowed=False,
            exceeded_field=field,
            final_status="error.budget",
            error_code="budget_exhausted",
            partial_output_required=True,
            resumable=True,
            message=f"El paso excedería '{field}' ({projected} > {limit}).",
            suggestion=(
                "Entrega el trabajo parcial marcado como incompleto, registra bloqueadores "
                "en el handoff y permite reanudar tras ampliar el presupuesto."
            ),
        )
