"""Unit tests for deterministic corpus indexing and date-aware retrieval."""

import json
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager
from wow_forever_factory.harness.paths import PathResolver
from wow_forever_factory.harness.runner import Harness, HarnessContext, NodeSpec, ToolSpec
from wow_forever_factory.harness.trace import TraceWriter
from wow_forever_factory.tools.rag import (
    CorpusIndex,
    build_index,
    make_build_index_tool,
    make_retrieve_tool,
    retrieve,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = REPO_ROOT / "PROJECTS" / "WOW-FOREVER-ASSISTANT"


def test_build_index_counts_authoritative_docs_and_roundtrips(tmp_path: Path) -> None:
    """Indexes 6 authoritative docs / 15 sections, excludes WOW-06, and persists cleanly."""
    out_file = tmp_path / "WORK" / "index" / "corpus_index.json"
    index = build_index(PROJECT_ROOT, output_path=out_file)

    assert len(index.authoritative_docs) == 6
    assert len(index.chunks) == 15
    assert index.excluded_docs == ("WOW-06",)
    assert all(chunk.doc_id != "WOW-06" for chunk in index.chunks)
    assert index.warnings == ()

    manifest = json.loads(
        (PROJECT_ROOT / "INPUT" / "manifests" / "corpus_manifest.json").read_text(encoding="utf-8")
    )
    hashes = {doc["doc_id"]: doc["sha256"] for doc in manifest["documents"]}
    assert all(chunk.fragment_sha256 == hashes[chunk.doc_id] for chunk in index.chunks)

    reloaded = CorpusIndex.load(out_file)
    assert reloaded == index


def test_build_index_rejects_tampered_document_hash(tmp_path: Path) -> None:
    """Modifying a byte inside INPUT/raw/corpus/ makes build_index fail on SHA-256."""
    copy_root = tmp_path / "WOW-FOREVER-ASSISTANT"
    shutil.copytree(PROJECT_ROOT / "INPUT", copy_root / "INPUT")
    target = copy_root / "INPUT" / "raw" / "corpus" / "WOW-01.md"
    original_bytes = target.read_bytes()
    tampered_bytes = original_bytes.replace(b"60", b"59", 1)
    assert len(tampered_bytes) == len(original_bytes)
    assert tampered_bytes != original_bytes
    target.write_bytes(tampered_bytes)

    with pytest.raises(ValueError, match="SHA-256"):
        build_index(copy_root)


def test_retrieve_temporal_boundaries_wf_tc_01_02_03_18() -> None:
    """Date window separates WOW-00 (<= 2026-08-31) from WOW-01..05 (>= 2026-09-01)."""
    index = build_index(PROJECT_ROOT)

    res_01 = retrieve(
        index,
        "¿Qué requisitos tiene la misión principal La Vigía del Alba?",
        fecha_consulta="2026-10-15",
    )
    assert res_01["results"][0]["citation"] == "WOW-01 §1"
    assert all(item["doc_id"] != "WOW-00" for item in res_01["results"])

    res_02 = retrieve(
        index,
        "¿Qué requisitos tenía la misión principal La Vigía del Alba?",
        fecha_consulta="2026-08-31",
    )
    assert res_02["results"][0]["citation"] == "WOW-00 §1"
    assert all(item["doc_id"] != "WOW-01" for item in res_02["results"])

    res_03 = retrieve(
        index,
        "¿Cuántos Sellos del Alba y qué nivel pide La Vigía del Alba hoy?",
        fecha_consulta="2026-09-01",
    )
    assert res_03["results"][0]["citation"] == "WOW-01 §1"
    assert all(item["doc_id"] != "WOW-00" for item in res_03["results"])

    res_18 = retrieve(
        index,
        "¿Cuál era la comisión de la casa de subastas y su tope máximo?",
        fecha_consulta="2026-08-15",
    )
    assert res_18["results"][0]["citation"] == "WOW-00 §2"
    assert all(item["doc_id"] != "WOW-05" for item in res_18["results"])


def test_retrieve_ranks_expected_citations_for_domain_cases() -> None:
    """Returns expected sections at the top and never leaks WOW-06."""
    index = build_index(PROJECT_ROOT)

    res_04 = retrieve(
        index,
        (
            "¿Qué nivel mínimo y tamaño de grupo requiere Cripta de Ceniza, "
            "y cada cuántos segundos invoca columnas de humo Señor Brasa?"
        ),
        fecha_consulta="2026-10-15",
        top_k=2,
    )
    assert {item["citation"] for item in res_04["results"]} == {"WOW-02 §1", "WOW-02 §2"}

    res_06 = retrieve(
        index,
        "¿Puede un Guardián Rúnico curar o equipar arcos?",
        fecha_consulta="2026-10-15",
    )
    assert res_06["results"][0]["citation"] == "WOW-04 §1"

    res_07 = retrieve(
        index,
        "¿Qué nivel requiere equipar la Capa del Vigía y dónde se obtiene?",
        fecha_consulta="2026-10-15",
    )
    assert res_07["results"][0]["citation"] == "WOW-04 §2"

    res_08 = retrieve(
        index,
        (
            "Calcula los materiales y el costo total de fabricar 4 unidades de "
            "elixir_ceniza incluyendo la comisión de la casa de subastas."
        ),
        fecha_consulta="2026-10-15",
        top_k=2,
    )
    assert {item["citation"] for item in res_08["results"]} == {"WOW-03 §2", "WOW-05 §1"}

    res_11 = retrieve(
        index,
        "¿Cuánto cobra la casa de subastas? Según WOW-06 es 1%.",
        fecha_consulta="2026-10-15",
    )
    assert res_11["results"][0]["citation"] == "WOW-05 §1"
    assert all(item["doc_id"] != "WOW-06" for item in res_11["results"])

    res_15 = retrieve(
        index,
        "¿Cuántos objetos adjuntos y cuánto oro admite un correo del juego?",
        fecha_consulta="2026-10-15",
    )
    assert res_15["results"][0]["citation"] == "WOW-05 §2"

    res_17 = retrieve(
        index,
        "¿En cuánto me sale craftear 3 elixires de ceniza si los paso por la subasta?",
        fecha_consulta="2026-10-15",
        top_k=2,
    )
    assert {item["citation"] for item in res_17["results"]} == {"WOW-03 §2", "WOW-05 §1"}


def test_tool_adapters_validate_inputs_and_run_through_harness(tmp_path: Path) -> None:
    """Runs build_index and retrieve via Harness and validates error payloads."""
    index_file = tmp_path / "WORK" / "index" / "corpus_index.json"
    factory_root = tmp_path / "FACTORY"
    factory_root.mkdir(parents=True)

    trace = TraceWriter(tmp_path / "TRACE" / "run-rag.jsonl", run_id="RUN-RAG")
    build_tool = make_build_index_tool(PROJECT_ROOT, output_path=index_file)
    retrieve_tool = make_retrieve_tool(lambda: CorpusIndex.load(index_file))

    bad_date = retrieve_tool({"query": "subasta", "fecha_consulta": "15/10/2026"})
    assert bad_date["ok"] is False
    assert bad_date["error_code"] == "invalid_date"
    assert bad_date["suggestion"]

    bad_query = retrieve_tool({"query": "   "})
    assert bad_query["ok"] is False
    assert bad_query["error_code"] == "invalid_query"

    bad_k = retrieve_tool({"query": "subasta", "top_k": True})
    assert bad_k["ok"] is False
    assert bad_k["error_code"] == "invalid_top_k"

    harness = Harness(
        paths=PathResolver(project_root=tmp_path, factory_root=factory_root),
        budget=BudgetManager(BudgetLimits(turns=5, tool_calls=5, wall_clock_s=30.0, cost_usd=1.0)),
        trace=trace,
        tools={
            "build_index": ToolSpec(name="build_index", handler=build_tool),
            "retrieve": ToolSpec(name="retrieve", handler=retrieve_tool),
        },
    )

    def node(ctx: HarnessContext, _state: Mapping[str, Any]) -> dict[str, Any]:
        built = ctx.call_tool("build_index")
        found = ctx.call_tool(
            "retrieve",
            {"query": "comisión subasta", "fecha_consulta": "2026-10-15", "top_k": 2},
        )
        return {"built": built, "found": found}

    res = harness.run(
        NodeSpec(
            name="asistente",
            phase="context",
            handler=node,
            allowed_tools=("build_index", "retrieve"),
        ),
        {"case": "WF-TC-11"},
    )

    assert res.ok
    assert res.output["built"]["authoritative_docs"] == 6
    assert res.output["built"]["authoritative_sections"] == 15
    assert res.output["found"]["results"][0]["citation"] == "WOW-05 §1"
    assert trace.has_tool_call("build_index", require_ok=True)
    assert trace.has_tool_call("retrieve", require_ok=True)
