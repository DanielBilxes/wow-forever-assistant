"""Unit tests for the harness JSONL TraceWriter and PII redaction."""

import json
from pathlib import Path

from wow_forever_factory.harness.trace import TraceWriter, hash_canonical


def test_writes_jsonl_per_iteration_and_resumes_seq(tmp_path: Path) -> None:
    """Appends structured JSONL records and continues seq without duplicates on resume."""
    trace_file = tmp_path / "TRACE" / "run-001.jsonl"
    writer = TraceWriter(trace_file, run_id="RUN-001")
    ctx_hash = hash_canonical({"prefix": "stable", "version": 1})

    first = writer.append(
        phase="context",
        node="especificador",
        event_type="node_execution",
        status="ok",
        input_data={"query": "requisito"},
        context_hash=ctx_hash,
        tools=(),
        output_data={"pack": "ok"},
        prompt_tokens=100,
        cached_tokens=80,
        completion_tokens=20,
        latency_ms=42.5,
        cost_usd=0.002,
    )
    second = writer.append(
        phase="implement",
        node="implementador",
        event_type="tool_call",
        status="ok",
        input_data={"path": "WORK/app.py"},
        context_hash=ctx_hash,
        tools=("fs_work",),
        output_data={"ok": True},
    )

    resumed_writer = TraceWriter(trace_file, run_id="RUN-001")
    third = resumed_writer.append(
        phase="qa",
        node="verificador",
        event_type="tool_call",
        status="ok",
        context_hash=ctx_hash,
        tools=("run_tests",),
    )

    assert [first.seq, second.seq, third.seq] == [1, 2, 3]
    lines = trace_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3

    parsed_first = json.loads(lines[0])
    assert parsed_first["context_hash"] == ctx_hash
    assert parsed_first["tokens"] == {"prompt": 100, "cached": 80, "completion": 20}
    assert parsed_first["latency_ms"] == 42.5
    assert parsed_first["cost_usd"] == 0.002


def test_tc_f_08_persists_trace_event_on_error(tmp_path: Path) -> None:
    """Tool or node failures are persisted as structured trace events."""
    trace_file = tmp_path / "TRACE" / "run-err.jsonl"
    writer = TraceWriter(trace_file, run_id="RUN-ERR")

    writer.append(
        phase="implement",
        node="implementador",
        event_type="error",
        status="error",
        context_hash=hash_canonical({"step": 1}),
        tools=("run_tests",),
        error_code="tool_exception",
        error_message="RuntimeError: fallo simulado",
    )

    events = writer.read_events()
    assert len(events) == 1
    assert events[0].status == "error"
    assert events[0].error_code == "tool_exception"
    assert events[0].error_message == "RuntimeError: fallo simulado"


def test_redacts_rut_and_emails_without_touching_dates_or_ids(tmp_path: Path) -> None:
    """Chilean RUTs and email addresses are redacted across nested trace fields."""
    trace_file = tmp_path / "TRACE" / "run-pii.jsonl"
    writer = TraceWriter(trace_file, run_id="RUN-PII")

    writer.append(
        phase="qa",
        node="verificador",
        event_type="node_execution",
        status="ok",
        input_data={
            "nested": [
                "Mi RUT es 12.345.678-5 y también 9876543-K.",
                "Correo: usuario@ejemplo.cl",
                "Fecha 2026-10-20 y caso WF-TC-15",
            ]
        },
        context_hash=hash_canonical({"case": "WF-TC-15"}),
        output_data={"echo": "12.345.678-5"},
        error_message="Contacto fallido: admin@ues.example",
        warnings=("Aviso por RUT 12345678-k",),
    )

    raw_text = trace_file.read_text(encoding="utf-8")
    assert "12.345.678-5" not in raw_text
    assert "9876543-K" not in raw_text
    assert "12345678-k" not in raw_text
    assert "usuario@ejemplo.cl" not in raw_text
    assert "admin@ues.example" not in raw_text
    assert "[RUT_REDACTED]" in raw_text
    assert "[EMAIL_REDACTED]" in raw_text
    assert "2026-10-20" in raw_text
    assert "WF-TC-15" in raw_text


def test_tc_f_10_cross_checks_claimed_tools_against_tool_calls(tmp_path: Path) -> None:
    """Denied attempts do not satisfy tool_call verification."""
    trace_file = tmp_path / "TRACE" / "run-check.jsonl"
    writer = TraceWriter(trace_file, run_id="RUN-CHECK")
    ctx_hash = hash_canonical({"check": True})

    writer.append(
        phase="implement",
        node="implementador",
        event_type="policy_denied",
        status="denied",
        context_hash=ctx_hash,
        tools=("shell_exec",),
        error_code="tool_not_registered",
    )
    writer.append(
        phase="qa",
        node="verificador",
        event_type="tool_call",
        status="ok",
        context_hash=ctx_hash,
        tools=("run_tests",),
    )

    missing = writer.verify_claimed_tools(
        ("run_tests", "e2e_browser", "shell_exec", "run_tests"),
        require_ok=True,
    )
    assert missing == ["e2e_browser", "shell_exec"]


def test_hash_canonical_ignores_key_order() -> None:
    """Canonical hashing is identical regardless of dict key insertion order."""
    h1 = hash_canonical({"b": 2, "a": {"y": 1, "x": 0}})
    h2 = hash_canonical({"a": {"x": 0, "y": 1}, "b": 2})

    assert h1 == h2
    assert len(h1) == 64
