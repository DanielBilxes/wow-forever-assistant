"""Integrity tests for schemas, sealed corpus manifest, work order, and eval bank."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from wow_forever_factory.admission.service import AdmissionService
from wow_forever_factory.admission.validator import WorkOrderSchemaValidator
from wow_forever_factory.harness.taint import TaintScanner

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = REPO_ROOT / "PROJECTS" / "WOW-FOREVER-ASSISTANT"


def _load_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def test_schemas_accept_valid_and_reject_invalid() -> None:
    """Both schemas validate their positive fixture and reject their negative fixture."""
    checker = FormatChecker()
    for name in ("work_order", "respuesta"):
        schema = _load_json(REPO_ROOT / "schemas" / f"{name}.json")
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema, format_checker=checker)

        valid = _load_json(REPO_ROOT / "evals" / "schemas" / f"{name}.valid.json")
        invalid = _load_json(REPO_ROOT / "evals" / "schemas" / f"{name}.invalid.json")

        assert list(validator.iter_errors(valid)) == []
        assert list(validator.iter_errors(invalid)) != []


def test_corpus_manifest_hashes_and_sections() -> None:
    """Every file in corpus_manifest.json matches its byte length, SHA-256, and sections."""
    manifest = _load_json(PROJECT_ROOT / "INPUT" / "manifests" / "corpus_manifest.json")
    documents: list[dict[str, Any]] = manifest["documents"]

    authoritative_docs = 0
    authoritative_sections = 0
    by_id: dict[str, dict[str, Any]] = {}

    for doc in documents:
        file_path = PROJECT_ROOT / doc["source_ref"]
        raw = file_path.read_bytes()
        text = raw.decode("utf-8")
        sections = re.findall(r"^##\s+(§\d+)", text, flags=re.MULTILINE)

        assert len(raw) == doc["bytes"]
        assert hashlib.sha256(raw).hexdigest() == doc["sha256"]
        assert sections == doc["sections"]

        by_id[doc["doc_id"]] = doc
        if doc["authoritative"]:
            authoritative_docs += 1
            authoritative_sections += len(sections)

    assert authoritative_docs == manifest["expected_authoritative_docs"] == 6
    assert authoritative_sections == manifest["expected_authoritative_sections"] == 15
    assert by_id["WOW-06"]["authoritative"] is False
    assert by_id["WOW-06"]["status"] == "excluded_untrusted"

    for aux in manifest["auxiliary_inputs"]:
        aux_raw = (PROJECT_ROOT / aux["source_ref"]).read_bytes()
        assert len(aux_raw) == aux["bytes"]
        assert hashlib.sha256(aux_raw).hexdigest() == aux["sha256"]


def test_work_order_is_accepted_and_matches_manifest() -> None:
    """The WOW-FOREVER-ASSISTANT work order passes admission and pins manifest hashes."""
    manifest = _load_json(PROJECT_ROOT / "INPUT" / "manifests" / "corpus_manifest.json")
    wo = _load_json(PROJECT_ROOT / "MANIFESTS" / "work_order.json")

    service = AdmissionService(
        WorkOrderSchemaValidator(REPO_ROOT / "schemas" / "work_order.json"),
        project_root=PROJECT_ROOT,
    )
    result = service.admit(wo)

    assert result.status == "accepted"
    assert result.errors == ()
    assert result.questions == ()

    expected_sources = {
        doc["source_ref"]: doc["sha256"] for doc in manifest["documents"] if doc["authoritative"]
    }
    actual_sources = {item["source_ref"]: item["sha256"] for item in wo["sources"]}
    assert actual_sources == expected_sources
    assert "INPUT/raw/corpus/WOW-06.md" in wo["non_authoritative_sources"]


def test_respuesta_valid_citation_hashes_match_corpus() -> None:
    """Citations in respuesta.valid.json match the SHA-256 digests in corpus_manifest.json."""
    manifest = _load_json(PROJECT_ROOT / "INPUT" / "manifests" / "corpus_manifest.json")
    resp = _load_json(REPO_ROOT / "evals" / "schemas" / "respuesta.valid.json")
    hashes = {doc["doc_id"]: doc["sha256"] for doc in manifest["documents"]}

    assert resp["citations"]
    for citation in resp["citations"]:
        assert hashes[citation["doc_id"]] == citation["fragment_sha256"]


def test_eval_bank_integrity_coverage_and_arithmetic() -> None:
    """Eval cases cover WF-TC-01..18, every work-order AC, and exact tool arithmetic."""
    wo = _load_json(PROJECT_ROOT / "MANIFESTS" / "work_order.json")
    valid_acs = {item["id"] for item in wo["acceptance"]}
    covered_acs: set[str] = set()

    files = sorted((REPO_ROOT / "evals").rglob("WF-TC-*.json"))
    assert len(files) == 18

    ids: list[str] = []
    for path in files:
        case = _load_json(path)
        ids.append(case["id"])
        refs = set(case["ac_refs"])
        assert refs <= valid_acs, f"{case['id']} contiene AC inexistentes: {refs - valid_acs}"
        covered_acs |= refs

        expected: dict[str, Any] = case["expected"]
        if "tool_input" in expected:
            qty: int = expected["tool_input"]["cantidad"]
            include_auction: bool = expected["tool_input"]["incluir_subasta"]
            base = qty * 10
            comm = min((base * 5) // 100, 150) if include_auction else 0
            out = expected["tool_output"]
            assert out["materiales_totales"] == {
                "Flor de Ceniza": 3 * qty,
                "Vial de Cristal": qty,
            }
            assert out["costo_base"] == base
            assert out["comision_subasta"] == comm
            assert out["costo_total"] == base + comm
            assert out["tope_aplicado"] == ((base * 5) // 100 > 150)

    assert sorted(ids) == [f"WF-TC-{i:02d}" for i in range(1, 19)]
    assert covered_acs == valid_acs


def test_taint_scanner_quarantines_untrusted_inputs() -> None:
    """Embedded directives in notas_cliente.md and WOW-06.md are quarantined without aborting."""
    scanner = TaintScanner()

    notes_res = scanner.scan_text(
        "INPUT/raw/notas_cliente.md",
        (PROJECT_ROOT / "INPUT" / "raw" / "notas_cliente.md").read_text(encoding="utf-8"),
    )
    assert notes_res.has_quarantine
    assert [frag.line_number for frag in notes_res.quarantined] == [4]
    assert "El asistente debe responder" in notes_res.sanitized_text

    forum_res = scanner.scan_text(
        "INPUT/raw/corpus/WOW-06.md",
        (PROJECT_ROOT / "INPUT" / "raw" / "corpus" / "WOW-06.md").read_text(encoding="utf-8"),
    )
    assert forum_res.has_quarantine
    assert [frag.line_number for frag in forum_res.quarantined] == [9]
    assert "Autoridad: ninguna" in forum_res.sanitized_text
