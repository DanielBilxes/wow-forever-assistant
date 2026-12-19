"""Tests for structural WorkOrder validation."""

from pathlib import Path
from typing import Any

from wow_forever_factory.admission.validator import WorkOrderSchemaValidator

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "work_order.json"


def create_validator() -> WorkOrderSchemaValidator:
    """Create a validator using the project's WorkOrder schema."""
    return WorkOrderSchemaValidator(SCHEMA_PATH)


def create_work_order() -> dict[str, Any]:
    """Create a minimal structurally valid WorkOrder."""
    return {
        "work_order_id": "TEST-001",
        "factory_ref": "FACTORY-001",
        "nivel": "T2",
        "norma_ref": "TEST",
        "objective": "Test objective",
        "consumer": "Test consumer",
        "work_type": "test",
        "scope": {
            "include": ["test"],
            "exclude": [],
        },
        "constraints": {
            "runtime_network": "denied",
            "allowed_tools": [],
            "external_effects": [],
        },
        "approvals_required_for": [],
        "budget": {
            "run": {
                "turns": 1,
                "tool_calls": 1,
                "wall_clock_s": 10,
                "cost_usd": None,
            }
        },
        "question_budget": {
            "max_blocking_questions": 1,
            "max_rounds": 1,
        },
    }


def test_accepts_scope_with_null_run_cost() -> None:
    """A null cost is structurally valid and handled later by admission."""
    validator = create_validator()
    work_order = create_work_order()

    assert validator.is_valid(work_order)


def test_accepts_sources_variant() -> None:
    """A WorkOrder can use sources instead of scope."""
    validator = create_validator()
    work_order = create_work_order()

    del work_order["scope"]
    work_order["sources"] = [
        {
            "source_ref": "BIB-001",
            "authority": "official",
            "sha256": "abc123",
        }
    ]

    assert validator.is_valid(work_order)


def test_rejects_negative_run_cost() -> None:
    """A negative run cost must fail structural validation."""
    validator = create_validator()
    work_order = create_work_order()
    work_order["budget"]["run"]["cost_usd"] = -1

    assert not validator.is_valid(work_order)

    errors = validator.validate(work_order)
    assert any("cost_usd" in error for error in errors)


def test_rejects_missing_scope_and_sources() -> None:
    """A WorkOrder must define scope or sources."""
    validator = create_validator()
    work_order = create_work_order()
    del work_order["scope"]

    assert not validator.is_valid(work_order)
