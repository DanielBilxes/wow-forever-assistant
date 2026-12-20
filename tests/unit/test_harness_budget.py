"""Unit tests for pre-spend budget enforcement and handoffs."""

import pytest

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager, BudgetUsage


def test_tc_f_12_blocks_before_spend_and_builds_resumable_handoff() -> None:
    """Denies implement spend before mutating usage and returns error.budget handoff."""
    manager = BudgetManager(
        BudgetLimits(turns=20, tool_calls=50, wall_clock_s=600.0, cost_usd=1.00),
        initial_usage=BudgetUsage(turns=4, tool_calls=12, wall_clock_s=120.0, cost_usd=0.60),
    )

    check = manager.check_before_spend(turns=1, tool_calls=5, wall_clock_s=60.0, cost_usd=0.75)

    assert not check.allowed
    assert check.exceeded_field == "cost_usd"
    assert check.final_status == "error.budget"
    assert check.error_code == "budget_exhausted"
    assert check.partial_output_required
    assert check.resumable
    assert check.suggestion
    assert manager.usage.cost_usd == pytest.approx(0.60)

    handoff = manager.build_exhaustion_handoff(
        check=check,
        blocked_phase="implement",
        completed_phases=("intake", "specify", "clarify", "context", "plan", "tasks"),
        blockers=("cost_usd insuficiente para completar implement",),
    )
    assert handoff.status == "error.budget"
    assert not handoff.output_complete
    assert handoff.resumable
    assert handoff.to_dict()["blocked_phase"] == "implement"


def test_blocks_when_turns_tool_calls_or_wall_clock_exceeded() -> None:
    """Each hard dimension stops execution before exceeding its cap."""
    turns_mgr = BudgetManager(BudgetLimits(turns=2, tool_calls=10, wall_clock_s=60.0, cost_usd=5.0))
    turns_mgr.record_spend(turns=2)
    assert turns_mgr.check_before_spend(turns=1).exceeded_field == "turns"

    tools_mgr = BudgetManager(
        BudgetLimits(turns=10, tool_calls=30, wall_clock_s=60.0, cost_usd=5.0)
    )
    tools_mgr.record_spend(tool_calls=28)
    assert tools_mgr.check_before_spend(tool_calls=3).exceeded_field == "tool_calls"

    clock_mgr = BudgetManager(
        BudgetLimits(turns=10, tool_calls=30, wall_clock_s=600.0, cost_usd=5.0)
    )
    clock_mgr.record_spend(wall_clock_s=590.0)
    assert clock_mgr.check_before_spend(wall_clock_s=15.0).exceeded_field == "wall_clock_s"


def test_blocks_unconfigured_null_cost_budget() -> None:
    """A null cost_usd prevents spending and asks for user input."""
    manager = BudgetManager(BudgetLimits(turns=10, tool_calls=10, wall_clock_s=60.0, cost_usd=None))

    check = manager.check_before_spend(cost_usd=0.01)

    assert not check.allowed
    assert check.exceeded_field == "cost_usd"
    assert check.final_status == "needs_user_input"
    assert check.error_code == "budget_not_configured"


def test_records_spend_tracks_cache_hit_ratio_and_float_tolerance() -> None:
    """Records usage accurately, handles 0.1+0.2 tolerance, and computes cache ratio."""
    manager = BudgetManager(BudgetLimits(turns=5, tool_calls=10, wall_clock_s=30.0, cost_usd=0.30))

    manager.record_spend(
        turns=1,
        tool_calls=2,
        wall_clock_s=5.0,
        cost_usd=0.10,
        prompt_tokens=1000,
        cached_tokens=750,
        completion_tokens=200,
    )
    assert manager.check_before_spend(cost_usd=0.20).allowed
    manager.record_spend(cost_usd=0.20, prompt_tokens=1000, cached_tokens=250)

    assert manager.usage.cache_hit_ratio == pytest.approx(0.5)
    remaining = manager.remaining()
    assert remaining["turns"] == 4
    assert remaining["tool_calls"] == 8
    assert remaining["wall_clock_s"] == pytest.approx(25.0)
    assert remaining["cost_usd"] == pytest.approx(0.0)


def test_rejects_invalid_budget_values() -> None:
    """Invalid negative deltas return structured errors and invalid inputs raise ValueError."""
    manager = BudgetManager(BudgetLimits(turns=5, tool_calls=5, wall_clock_s=10.0, cost_usd=1.0))

    negative = manager.check_before_spend(cost_usd=-0.5)
    assert not negative.allowed
    assert negative.error_code == "invalid_budget_delta"

    with pytest.raises(ValueError):
        BudgetLimits(turns=-1, tool_calls=1, wall_clock_s=1.0, cost_usd=1.0)

    with pytest.raises(ValueError):
        BudgetUsage(prompt_tokens=10, cached_tokens=20)
