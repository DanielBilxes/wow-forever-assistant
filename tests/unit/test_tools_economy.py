"""Unit tests for deterministic crafting cost and auction fee calculations."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager
from wow_forever_factory.harness.paths import PathResolver
from wow_forever_factory.harness.runner import Harness, HarnessContext, NodeSpec, ToolSpec
from wow_forever_factory.harness.trace import TraceWriter
from wow_forever_factory.tools.economy import calc_craft_cost, calc_craft_cost_tool


def test_wf_tc_08_09_17_calc_craft_cost_cases() -> None:
    """Matches exact expected outputs for WF-TC-08, WF-TC-09, and WF-TC-17."""
    case_08 = calc_craft_cost("elixir_ceniza", 4, incluir_subasta=True)
    assert case_08 == {
        "ok": True,
        "materiales_totales": {"Flor de Ceniza": 12, "Vial de Cristal": 4},
        "costo_base": 40,
        "comision_subasta": 2,
        "costo_total": 42,
        "tope_aplicado": False,
        "fuente": "[WOW-03 §2, WOW-05 §1]",
    }

    case_09 = calc_craft_cost("elixir_ceniza", 400, incluir_subasta=True)
    assert case_09 == {
        "ok": True,
        "materiales_totales": {"Flor de Ceniza": 1200, "Vial de Cristal": 400},
        "costo_base": 4000,
        "comision_subasta": 150,
        "costo_total": 4150,
        "tope_aplicado": True,
        "fuente": "[WOW-03 §2, WOW-05 §1]",
    }

    case_17 = calc_craft_cost("elixir_ceniza", 3, incluir_subasta=True)
    assert case_17["costo_base"] == 30
    assert case_17["comision_subasta"] == 1
    assert case_17["costo_total"] == 31
    assert case_17["tope_aplicado"] is False


def test_without_auction_and_cap_boundary() -> None:
    """Handles no-auction quotes and exact 150-gold auction fee cap boundary."""
    no_auction = calc_craft_cost("elixir_ceniza", 5, incluir_subasta=False)
    assert no_auction["comision_subasta"] == 0
    assert no_auction["costo_total"] == 50
    assert no_auction["tope_aplicado"] is False
    assert no_auction["fuente"] == "[WOW-03 §2]"

    exact_cap = calc_craft_cost("elixir_ceniza", 300, incluir_subasta=True)
    assert exact_cap["costo_base"] == 3000
    assert exact_cap["comision_subasta"] == 150
    assert exact_cap["tope_aplicado"] is False

    over_cap = calc_craft_cost("elixir_ceniza", 302, incluir_subasta=True)
    assert over_cap["costo_base"] == 3020
    assert over_cap["comision_subasta"] == 150
    assert over_cap["tope_aplicado"] is True


def test_tool_adapter_returns_structured_errors() -> None:
    """Invalid tool inputs return ok=False with error_code and suggestion."""
    bad_recipe = calc_craft_cost_tool({"receta_id": "pocion_falsa", "cantidad": 2})
    assert bad_recipe["ok"] is False
    assert bad_recipe["error_code"] == "recipe_not_found"
    assert bad_recipe["suggestion"]

    missing_qty = calc_craft_cost_tool({"receta_id": "elixir_ceniza"})
    assert missing_qty["ok"] is False
    assert missing_qty["error_code"] == "invalid_quantity"

    bool_qty = calc_craft_cost_tool({"receta_id": "elixir_ceniza", "cantidad": True})
    assert bool_qty["ok"] is False
    assert bool_qty["error_code"] == "invalid_quantity"

    bad_flag = calc_craft_cost_tool(
        {"receta_id": "elixir_ceniza", "cantidad": 2, "incluir_subasta": "si"}
    )
    assert bad_flag["ok"] is False
    assert bad_flag["error_code"] == "invalid_flag"


def test_toolspec_integration_through_harness(tmp_path: Path) -> None:
    """Runs calc_craft_cost_tool inside Harness and verifies tool_call trace."""
    project_root = tmp_path / "PROJECTS" / "WOW-FOREVER-ASSISTANT"
    factory_root = tmp_path / "FACTORY"
    project_root.mkdir(parents=True)
    factory_root.mkdir(parents=True)

    trace = TraceWriter(project_root / "TRACE" / "run-calc.jsonl", run_id="RUN-CALC")
    harness = Harness(
        paths=PathResolver(project_root=project_root, factory_root=factory_root),
        budget=BudgetManager(BudgetLimits(turns=5, tool_calls=5, wall_clock_s=30.0, cost_usd=1.0)),
        trace=trace,
        tools={"calc_craft_cost": ToolSpec(name="calc_craft_cost", handler=calc_craft_cost_tool)},
    )

    def node(ctx: HarnessContext, _state: Mapping[str, Any]) -> dict[str, Any]:
        return ctx.call_tool(
            "calc_craft_cost",
            {"receta_id": "elixir_ceniza", "cantidad": 4, "incluir_subasta": True},
        )

    res = harness.run(
        NodeSpec(
            name="asistente",
            phase="implement",
            handler=node,
            allowed_tools=("calc_craft_cost",),
        ),
        {"case": "WF-TC-08"},
    )

    assert res.ok
    assert res.output["costo_total"] == 42
    assert trace.has_tool_call("calc_craft_cost", require_ok=True)
