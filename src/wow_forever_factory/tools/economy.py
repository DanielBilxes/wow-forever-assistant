"""Deterministic crafting cost and auction fee calculator for WoW Forever."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

AUCTION_FEE_RATE_PCT = 5
AUCTION_FEE_CAP = 150


@dataclass(frozen=True)
class RecipeIngredient:
    """Single material entry required per crafted unit."""

    name: str
    quantity: int
    unit_cost_gold: int


@dataclass(frozen=True)
class Recipe:
    """Authoritative crafting recipe definition anchored to corpus citations."""

    recipe_id: str
    display_name: str
    source_ref: str
    ingredients: tuple[RecipeIngredient, ...]

    @property
    def unit_base_cost(self) -> int:
        """Return total material cost in gold for one crafted unit."""
        return sum(item.quantity * item.unit_cost_gold for item in self.ingredients)


RECIPES: dict[str, Recipe] = {
    "elixir_ceniza": Recipe(
        recipe_id="elixir_ceniza",
        display_name="Elixir de Ceniza",
        source_ref="WOW-03 §2",
        ingredients=(
            RecipeIngredient(name="Flor de Ceniza", quantity=3, unit_cost_gold=2),
            RecipeIngredient(name="Vial de Cristal", quantity=1, unit_cost_gold=4),
        ),
    ),
}


def _error(error_code: str, message: str, suggestion: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": error_code,
        "message": message,
        "suggestion": suggestion,
    }


def calc_craft_cost(
    receta_id: str,
    cantidad: int,
    incluir_subasta: bool = False,
) -> dict[str, Any]:
    """Compute exact crafting materials, auction fee, and source citations."""
    normalized_id = receta_id.strip().casefold()
    recipe = RECIPES.get(normalized_id)
    if recipe is None:
        available = ", ".join(sorted(RECIPES))
        return _error(
            "recipe_not_found",
            f"La receta '{receta_id}' no existe en el catálogo autorizado.",
            f"Usa un receta_id válido: {available}.",
        )

    if isinstance(cantidad, bool) or cantidad <= 0:
        return _error(
            "invalid_quantity",
            "La cantidad debe ser un entero positivo.",
            "Indica una cantidad entera >= 1 (por ejemplo, cantidad=4).",
        )

    materiales = {item.name: item.quantity * cantidad for item in recipe.ingredients}
    costo_base = recipe.unit_base_cost * cantidad

    if incluir_subasta:
        raw_commission = (costo_base * AUCTION_FEE_RATE_PCT) // 100
        tope_aplicado = raw_commission > AUCTION_FEE_CAP
        comision_subasta = min(raw_commission, AUCTION_FEE_CAP)
        fuente = f"[{recipe.source_ref}, WOW-05 §1]"
    else:
        comision_subasta = 0
        tope_aplicado = False
        fuente = f"[{recipe.source_ref}]"

    return {
        "ok": True,
        "materiales_totales": materiales,
        "costo_base": costo_base,
        "comision_subasta": comision_subasta,
        "costo_total": costo_base + comision_subasta,
        "tope_aplicado": tope_aplicado,
        "fuente": fuente,
    }


def calc_craft_cost_tool(args: Mapping[str, Any]) -> dict[str, Any]:
    """Harness ToolSpec adapter validating untrusted mapping arguments."""
    raw_receta = args.get("receta_id")
    if not isinstance(raw_receta, str) or not raw_receta.strip():
        available = ", ".join(sorted(RECIPES))
        return _error(
            "invalid_recipe_id",
            "Falta 'receta_id' o no es un texto válido.",
            f"Envía un texto con un receta_id registrado: {available}.",
        )

    raw_cantidad = args.get("cantidad")
    if isinstance(raw_cantidad, bool) or not isinstance(raw_cantidad, int) or raw_cantidad <= 0:
        return _error(
            "invalid_quantity",
            "El parámetro 'cantidad' debe ser un entero >= 1.",
            "Solicita aclaración al usuario o envía una cantidad entera positiva.",
        )

    raw_subasta = args.get("incluir_subasta", False)
    if not isinstance(raw_subasta, bool):
        return _error(
            "invalid_flag",
            "El parámetro 'incluir_subasta' debe ser booleano (true/false).",
            "Envía incluir_subasta como true o false.",
        )

    return calc_craft_cost(
        receta_id=raw_receta,
        cantidad=raw_cantidad,
        incluir_subasta=raw_subasta,
    )
