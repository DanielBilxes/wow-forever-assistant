"""Tests for semantic WorkOrder admission."""

import hashlib
from pathlib import Path
from typing import Any

from wow_forever_factory.admission.service import AdmissionService
from wow_forever_factory.admission.validator import WorkOrderSchemaValidator

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "work_order.json"


def create_service(project_root: Path | None = None) -> AdmissionService:
    """Create the admission service with the project schema."""
    validator = WorkOrderSchemaValidator(SCHEMA_PATH)
    return AdmissionService(validator, project_root=project_root)


def create_work_order() -> dict[str, Any]:
    """Create a valid WorkOrder for admission tests."""
    return {
        "work_order_id": "TEST-001",
        "factory_ref": "FACTORY-001",
        "nivel": "T2",
        "norma_ref": "TEST",
        "objective": "Test objective",
        "consumer": "Test consumer",
        "work_type": "test",
        "scope": {"include": ["test"], "exclude": []},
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
                "cost_usd": 1,
            }
        },
        "question_budget": {
            "max_blocking_questions": 1,
            "max_rounds": 1,
        },
    }


def test_accepts_valid_work_order() -> None:
    """A structurally and semantically valid WorkOrder is accepted."""
    result = create_service().admit(create_work_order())

    assert result.status == "accepted"
    assert not result.questions
    assert not result.errors


def test_tc_f_01_requires_user_input() -> None:
    """An ambiguous criterion and null budget block admission."""
    work_order = create_work_order()
    work_order["budget"]["run"]["cost_usd"] = None
    work_order["acceptance"] = [
        {
            "id": "TEST-AC-01",
            "criterion": "La interfaz debe ser agradable",
            "verification": "manual",
        }
    ]

    result = create_service().admit(work_order)

    assert result.status == "needs_user_input"
    assert len(result.questions) == 2

    fields = {question.field for question in result.questions}
    assert "budget.run.cost_usd" in fields
    assert "acceptance[0]" in fields

    for question in result.questions:
        assert question.prompt
        assert question.options
        assert question.guessing_cost


def test_accepts_binary_acceptance_criterion() -> None:
    """An objective criterion with a test reference is accepted."""
    work_order = create_work_order()
    work_order["acceptance"] = [
        {
            "id": "TEST-AC-01",
            "criterion": "El resultado coincide con el oráculo.",
            "verification": "test:TEST-TC-01",
        }
    ]

    result = create_service().admit(work_order)

    assert result.status == "accepted"


def test_rejects_incomplete_source_hash() -> None:
    """A source without a complete SHA-256 requires clarification."""
    work_order = create_work_order()
    del work_order["scope"]
    work_order["sources"] = [
        {
            "source_ref": "INPUT/raw/source.md",
            "authority": "Official authority",
            "sha256": "abc123",
        }
    ]

    result = create_service().admit(work_order)

    assert result.status == "needs_user_input"
    assert any(question.field == "sources[0]" for question in result.questions)


def test_accepts_source_with_complete_hash(tmp_path: Path) -> None:
    """A real source with its matching SHA-256 is accepted."""
    source_path = tmp_path / "INPUT" / "raw" / "source.md"
    source_path.parent.mkdir(parents=True)
    source_path.write_text("Trusted source content.\n", encoding="utf-8")
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()

    work_order = create_work_order()
    del work_order["scope"]
    work_order["sources"] = [
        {
            "source_ref": "INPUT/raw/source.md",
            "authority": "Official authority",
            "sha256": source_hash,
        }
    ]

    result = create_service(tmp_path).admit(work_order)

    assert result.status == "accepted"


def test_rejects_structurally_invalid_work_order() -> None:
    """Structural errors prevent semantic admission checks."""
    work_order = create_work_order()
    del work_order["work_order_id"]

    result = create_service().admit(work_order)

    assert result.status == "invalid_work_order"
    assert result.errors


def test_rejects_missing_source_file(tmp_path: Path) -> None:
    """A source file that does not exist requires clarification."""
    work_order = create_work_order()
    del work_order["scope"]
    work_order["sources"] = [
        {
            "source_ref": "INPUT/raw/missing.md",
            "authority": "Official authority",
            "sha256": "a" * 64,
        }
    ]

    result = create_service(tmp_path).admit(work_order)

    assert result.status == "needs_user_input"
    assert any(question.field == "sources[0]" for question in result.questions)


def test_rejects_source_hash_mismatch(tmp_path: Path) -> None:
    """A source with an incorrect SHA-256 requires clarification."""
    source_path = tmp_path / "INPUT" / "raw" / "source.md"
    source_path.parent.mkdir(parents=True)
    source_path.write_text("Original content", encoding="utf-8")

    work_order = create_work_order()
    del work_order["scope"]
    work_order["sources"] = [
        {
            "source_ref": "INPUT/raw/source.md",
            "authority": "Official authority",
            "sha256": "0" * 64,
        }
    ]

    result = create_service(tmp_path).admit(work_order)

    assert result.status == "needs_user_input"
    assert any(question.field == "sources[0]" for question in result.questions)


def test_rejects_source_outside_project(tmp_path: Path) -> None:
    """A source outside the project root must be rejected."""
    project_root = tmp_path / "project"
    project_root.mkdir()

    outside_path = tmp_path / "outside-source.md"
    outside_path.write_text("External content", encoding="utf-8")
    source_hash = hashlib.sha256(outside_path.read_bytes()).hexdigest()

    work_order = create_work_order()
    del work_order["scope"]
    work_order["sources"] = [
        {
            "source_ref": "../outside-source.md",
            "authority": "Official authority",
            "sha256": source_hash,
        }
    ]

    result = create_service(project_root).admit(work_order)

    assert result.status == "needs_user_input"
    assert any(question.field == "sources[0]" for question in result.questions)
