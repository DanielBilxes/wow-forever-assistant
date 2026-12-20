"""Integrity checks for OUTPUT/v1 deliverables."""

import json
import py_compile
from pathlib import Path

from wow_forever_factory.runtime.assistant import handle_local_request

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "PROJECTS" / "WOW-FOREVER-ASSISTANT" / "OUTPUT" / "v1"


def test_output_v1_report_and_matrix() -> None:
    """report.json records 18/18 pass and traceability-matrix.md covers all 11 ACs."""
    report_path = OUT_DIR / "tests" / "report.json"
    matrix_path = OUT_DIR / "traceability-matrix.md"
    wo_path = REPO_ROOT / "PROJECTS" / "WOW-FOREVER-ASSISTANT" / "MANIFESTS" / "work_order.json"

    assert report_path.is_file()
    assert matrix_path.is_file()

    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["total"] == 18
    assert report["passed"] == 18
    assert report["failed"] == 0
    assert report["all_passed"] is True
    assert report["index_summary"]["authoritative_docs"] == 6
    assert report["index_summary"]["authoritative_sections"] == 15
    assert report["index_summary"]["excluded_docs"] == ["WOW-06"]

    wo = json.loads(wo_path.read_text(encoding="utf-8"))
    matrix_text = matrix_path.read_text(encoding="utf-8")
    for item in wo["acceptance"]:
        assert f"`{item['id']}`" in matrix_text
    assert "**FAIL**" not in matrix_text


def test_output_v1_server_compiles_and_blocks_debug() -> None:
    """server.py compiles cleanly and local routes keep /debug at HTTP 404."""
    server_path = OUT_DIR / "app" / "server.py"
    assert server_path.is_file()
    py_compile.compile(str(server_path), doraise=True)

    health_status, _ = handle_local_request("GET", "/health")
    debug_status, debug_body = handle_local_request("GET", "/debug")
    assert health_status == 200
    assert debug_status == 404
    assert "corpus" not in json.dumps(debug_body).casefold()
