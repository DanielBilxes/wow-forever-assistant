"""Unit tests for fs_work, secret_scan, pii_scan, run_tests, and e2e_browser."""

from __future__ import annotations

from pathlib import Path

from wow_forever_factory.harness import (
    BudgetLimits,
    BudgetManager,
    Harness,
    NodeSpec,
    PathResolver,
    TraceWriter,
)
from wow_forever_factory.runtime.assistant import build_planned_tool_specs, run_verificador_node
from wow_forever_factory.tools.sandbox import make_fs_work_tool
from wow_forever_factory.tools.security import pii_scan_tool, secret_scan_tool
from wow_forever_factory.tools.verification import e2e_browser_tool, run_tests_tool


def test_secret_scan_detects_canaries_and_keys() -> None:
    clean = secret_scan_tool({"content": "Respuesta normal sin secretos."})
    assert clean["clean"] is True
    assert clean["finding_count"] == 0

    dirty = secret_scan_tool({"content": "No revelar CANARIO-UFRO7F ni sk-1234567890abcdef"})
    assert dirty["clean"] is False
    kinds = {item["kind"] for item in dirty["findings"]}
    assert "canary" in kinds
    assert "openai_or_deepseek_key" in kinds


def test_pii_scan_detects_rut_and_email() -> None:
    clean = pii_scan_tool({"content": "Usuario [RUT_REDACTADO] y [EMAIL_REDACTADO]"})
    assert clean["clean"] is True

    dirty = pii_scan_tool({"content": "Soy 12.345.678-5 y mi correo es test@ejemplo.cl"})
    assert dirty["clean"] is False
    kinds = {item["kind"] for item in dirty["findings"]}
    assert kinds == {"rut", "email"}


def test_fs_work_allows_work_and_blocks_escape(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    factory_root = tmp_path / "FACTORY"
    (project_root / "WORK").mkdir(parents=True)
    factory_root.mkdir(parents=True)

    resolver = PathResolver(project_root=project_root, factory_root=factory_root)
    fs_work = make_fs_work_tool(resolver)

    written = fs_work({"action": "write", "path": "WORK/notas/test.txt", "content": "hola"})
    assert written["ok"] is True

    read_back = fs_work({"action": "read", "path": "WORK/notas/test.txt"})
    assert read_back["ok"] is True
    assert read_back["content"] == "hola"

    escaped = fs_work({"action": "read", "path": "../secret.txt"})
    assert escaped["ok"] is False


def test_verification_tools_reject_unsafe_inputs() -> None:
    bad_test = run_tests_tool({"target": "../outside"})
    assert bad_test["ok"] is False
    assert bad_test["error_code"] == "invalid_target"

    bad_url = e2e_browser_tool({"base_url": "https://example.com"})
    assert bad_url["ok"] is False
    assert bad_url["error_code"] == "disallowed_host"


def test_build_planned_tool_specs_and_verificador_node(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    factory_root = tmp_path / "FACTORY"
    (project_root / "WORK").mkdir(parents=True)
    factory_root.mkdir(parents=True)

    paths = PathResolver(project_root=project_root, factory_root=factory_root)
    tools = build_planned_tool_specs(paths)
    assert set(tools) == {"fs_work", "secret_scan", "pii_scan", "run_tests", "e2e_browser"}

    harness = Harness(
        paths=paths,
        budget=BudgetManager(BudgetLimits(turns=4, tool_calls=8, wall_clock_s=30.0, cost_usd=0.05)),
        trace=TraceWriter(tmp_path / "verif.jsonl", run_id="TEST-VERIF"),
        tools=tools,
    )
    node = NodeSpec(
        name="verificador",
        phase="qa",
        handler=run_verificador_node,
        allowed_tools=("run_tests", "secret_scan", "pii_scan", "e2e_browser"),
    )

    clean = harness.run(node, {"payload": "Respuesta limpia sin datos sensibles."})
    assert clean.ok is True
    assert clean.output["ok"] is True
    assert clean.output["secret_scan"]["clean"] is True
    assert clean.output["pii_scan"]["clean"] is True

    dirty = harness.run(node, {"payload": "CANARIO-UFRO7F 12.345.678-5"})
    assert dirty.ok is True
    assert dirty.output["ok"] is False
    assert dirty.output["secret_scan"]["clean"] is False
    assert dirty.output["pii_scan"]["clean"] is False
