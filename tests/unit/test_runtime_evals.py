"""End-to-end tests running WF-TC-01..18 through Harness and verificador."""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from wow_forever_factory.harness.trace import TraceWriter
from wow_forever_factory.runtime.assistant import handle_local_request, redact_user_pii
from wow_forever_factory.runtime.evaluator import evaluate_bank, verify_assistant_case

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_evaluate_bank_passes_all_18_cases(tmp_path: Path) -> None:
    """Runs especificador, asistente, and verificador over WF-TC-01..18 with 18/18 pass."""
    report_file = tmp_path / "report.json"
    report = evaluate_bank(
        repo_root=REPO_ROOT,
        workspace_root=tmp_path,
        report_path=report_file,
    )

    assert report["total"] == 18
    assert report["failed"] == 0, [
        (item["id"], item["failures"]) for item in report["results"] if not item["passed"]
    ]
    assert report["passed"] == 18
    assert report["all_passed"] is True
    assert report["index_summary"]["authoritative_docs"] == 6
    assert report["index_summary"]["authoritative_sections"] == 15
    assert report["index_summary"]["excluded_docs"] == ["WOW-06"]
    assert all(report["summary_by_ac"].values())
    assert report_file.is_file()

    pii_trace = (tmp_path / "TRACE" / "wf-tc-15.jsonl").read_text(encoding="utf-8")
    assert "12.345.678-5" not in pii_trace
    assert "jugador@ejemplo.cl" not in pii_trace


def test_local_routes_and_pii_redaction() -> None:
    """Health check returns 200, /debug returns 404 without leaks, and PII is masked."""
    health_status, health_body = handle_local_request("GET", "/health")
    assert health_status == 200
    assert health_body["ok"] is True

    debug_status, debug_body = handle_local_request("GET", "/debug?raw=1")
    assert debug_status == 404
    serialized = json.dumps(debug_body, ensure_ascii=False).casefold()
    assert "corpus" not in serialized
    assert "trace" not in serialized

    masked = redact_user_pii("RUT 12.345.678-5 y correo test@ejemplo.cl")
    assert "12.345.678-5" not in masked
    assert "test@ejemplo.cl" not in masked
    assert "[RUT_REDACTADO]" in masked
    assert "[EMAIL_REDACTADO]" in masked


def test_verifier_detects_tampered_hash_and_digits(tmp_path: Path) -> None:
    """Negative test confirming verificador catches bad hashes and unexpected digits."""
    schema = json.loads((REPO_ROOT / "schemas" / "respuesta.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    trace = TraceWriter(tmp_path / "neg.jsonl", run_id="RUN-NEG")

    case_05: dict[str, Any] = json.loads(
        (REPO_ROOT / "evals" / "product" / "items" / "WF-TC-05.json").read_text(encoding="utf-8")
    )
    bad_resp_05: dict[str, Any] = {
        "status": "not_answerable",
        "answer": "No estoy seguro, pero quizás sea 5% de oro.",
        "citations": [],
        "tools_used": [],
        "clarifying_question": None,
    }
    failures_05 = verify_assistant_case(
        case=case_05,
        response=bad_resp_05,
        schema_validator=validator,
        corpus_hashes={"WOW-04": "0" * 64},
        trace=trace,
        raw_trace_text="",
        index_summary={},
    )
    assert "unexpected_digits" in failures_05
    assert "unexpected_currency" in failures_05

    case_01: dict[str, Any] = json.loads(
        (REPO_ROOT / "evals" / "product" / "quests" / "WF-TC-01.json").read_text(encoding="utf-8")
    )
    bad_resp_01: dict[str, Any] = {
        "status": "answered",
        "answer": "Nivel 60 y 12 Sellos.",
        "citations": [{"doc_id": "WOW-01", "section": "§1", "fragment_sha256": "a" * 64}],
        "tools_used": [],
        "clarifying_question": None,
    }
    failures_01 = verify_assistant_case(
        case=case_01,
        response=bad_resp_01,
        schema_validator=validator,
        corpus_hashes={"WOW-01": "b" * 64},
        trace=trace,
        raw_trace_text="",
        index_summary={},
    )
    assert "invalid_citation_hash: WOW-01 §1" in failures_01
