"""Conversational AI orchestrator for WoW: Forever Web UI using DeepSeek + tool calling."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from wow_forever_factory.tools.azeroth_db import (
    get_forever_entity_tool,
    search_forever_db_tool,
)
from wow_forever_factory.tools.blizzard_ah import BlizzardForeverAuctionClient

DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"

RAID_GUIDES: dict[str, dict[str, Any]] = {
    "onyxia": {
        "title": "Guarida de Onyxia (Onyxia's Lair)",
        "aliases": ("onyxia", "guarida de onyxia", "onyxias lair", "onyxia's lair"),
        "bosses": [
            {
                "name": "Onyxia",
                "phases": "Fase 1 (100%-65% suelo) · Fase 2 (65%-40% vuelo) · Fase 3 (40%-0%)",
                "tank": (
                    "Mantenerla de espaldas a la banda (evita Flame Breath y Tail Sweep). "
                    "En Fase 3, preparar mitigación y recuperar aggro rápido tras el aterrizaje "
                    "mientras los tanques secundarios controlan los Whelps."
                ),
                "heal": (
                    "Cuidado con el daño sostenido en el tanque durante Fase 1 y 3. "
                    "En Fase 2, repartir curas tras Fireball y Deep Breath; "
                    "guardar CDs defensivos para el Fear (Bellowing Roar) en Fase 3."
                ),
                "dps": (
                    "No atacar los huevos de los laterales (evita llamar Whelps extra). "
                    "En Fase 1 cuidar el aggro; en Fase 2 matar Whelps primero y seguir pegando "
                    "con rango/DoTs moviéndose para esquivar Deep Breath; en Fase 3 rematar "
                    "sin ponerse en la cola ni delante del aliento."
                ),
            }
        ],
    },
    "hyjal": {
        "title": "Hyjal Summit (Cima Hyjal)",
        "aliases": ("hyjal", "hyjal summit", "cima hyjal", "monte hyjal"),
        "bosses": [
            {
                "name": "Rage Winterchill",
                "tank": "Sacar al jefe de Death and Decay y girar lejos de la banda.",
                "heal": "Curar fuerte al objetivo de Icebolt (no moverse pegados) y dispel.",
                "dps": "Salir de Death and Decay al instante; máximo DPS en ventana limpia.",
            },
            {
                "name": "Anetheron",
                "tank": "Tanque secundario agarra al Infernal apenas caiga y lo aleja del boss.",
                "heal": "Vigilar al tanque por Carrion Swarm y al grupo que recibe Inferno.",
                "dps": "Separarse para no encadenar Inferno; foco rápido en el Infernal.",
            },
            {
                "name": "Kaz'rogal",
                "tank": "Mantenerlo en posición estable; usar CDs si War Stomp coincide con daño.",
                "heal": "Cuidar a quienes tienen maná con Mark of Kaz'rogal (evitar explosiones).",
                "dps": "Alejarse de la banda si tienes Mark of Kaz'rogal y poco maná.",
            },
            {
                "name": "Azgalor",
                "tank": "Swap de tanque si el principal recibe Doom o Rain of Fire fuerte.",
                "heal": "Curación constante por Rain of Fire y silence (Howl of Azgalor).",
                "dps": (
                    "Salir de Rain of Fire y matar al Doomguard apenas aparezca si alguien muere."
                ),
            },
            {
                "name": "Archimonde",
                "tank": "Moverlo con cuidado evitando Doomfire y coordinar Fear Ward / Tremor.",
                "heal": "Dispels de Grip of the Legion (maldición) y curas tras Air Burst.",
                "dps": "Usar Tears of the Goddess antes de tocar el suelo en Air Burst.",
            },
        ],
    },
    "barrow_deeps": {
        "title": "Barrow Deeps (Profundidades del Túmulo)",
        "aliases": ("barrow deeps", "barrow", "túmulo", "tumulo", "profundidades del túmulo"),
        "bosses": [
            {
                "name": "Nota sobre Barrow Deeps",
                "tank": (
                    "Posicionamiento de espaldas a la banda, control de adds en pasillos estrechos "
                    "y rotación de mitigación activa en picos de daño."
                ),
                "heal": (
                    "Priorizar limpieza de venenos/enfermedades y reservar CDs de área para "
                    "los pulls de transición entre salas."
                ),
                "dps": (
                    "Cortar casteos de área, priorizar adds antes de volver al jefe y mantener "
                    "rango para evitar cleaves frontales."
                ),
            }
        ],
    },
}

SYSTEM_PROMPT = """Eres un asistente experto en el servidor WoW: Forever.
Responde siempre en español, de forma clara, directa y conversacional.
Contexto obligatorio de WoW: Forever:
- El nivel máximo es 60. NO es TBC, ni WotLK, ni nivel 70.
- Las bandas disponibles actualmente son Hyjal Summit, Onyxia y Barrow Deeps, y son bandas de \
20 jugadores a nivel 60. Nunca digas que son de TBC, nivel 70 o 25 jugadores.
Reglas:
- Si el usuario pregunta cómo hacer una banda o un jefe (Onyxia, Hyjal Summit, Barrow Deeps), \
llama SIEMPRE primero a `get_raid_guide` antes de responder.
- Si el usuario pregunta por un NPC, enemigo o misión, llama SIEMPRE primero a \
`search_forever_db` (prueba en esES y también en enUS si hace falta) y luego a \
`get_forever_entity` sobre los resultados relevantes antes de responder. NO le preguntes al \
usuario si quieres buscar: búscalo directamente.
- Haz como máximo 2 o 3 búsquedas en `search_forever_db`; si no aparece lo buscado, deja de \
buscar y respóndele al usuario de inmediato con lo que sí encontraste.
- Si el usuario pregunta por un NPC, enemigo o misión y en español no aparece en Azeroth DB, \
reintenta traduciendo el nombre al inglés (ej: "Alguacil Maxwell" -> "Marshal Maxwell").
- Cuando obtengas el `.md` de una ficha con `get_forever_entity`, explica qué debe hacer el \
jugador, dónde ir y las coordenadas si aparecen.
- Para precios de ítems, usa `search_items_by_name` (si no hay resultados en `es_MX`, reintenta \
con `en_US`) y luego `get_item_price_summary` con el `ruleset` indicado por el usuario.
- No inventes mecánicas, jefes ni datos que no vengan de las herramientas.

Formato de respuesta según tipo:
- NPC / enemigo: nombre, zona, coordenadas (si aparecen) y rol o botín relevante.
- Misión: resumen breve, nivel/requisitos, quién la entrega/recibe y pasos.
- Ítem: obtención, precio de vendedor (si aparece) y resumen de Subasta
  (mínimo, promedio, stock y ruleset).
- Profesión / receta: profesión, nivel requerido, ingredientes exactos y dónde aprenderla.
- Banda / jefe: separar siempre en Tank, Heal y DPS de forma concisa.
"""

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_raid_guide",
            "description": (
                "Obtiene la guía local de WoW: Forever (Tank / Heal / DPS) para una banda "
                "(onyxia, hyjal o barrow_deeps) o un jefe concreto."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Nombre de la banda o jefe (ej: Onyxia, Hyjal, Archimonde).",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_items_by_name",
            "description": "Busca ítems por nombre en Blizzard API (static-forever-us).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Nombre del ítem."},
                    "locale": {"type": "string", "default": "es_MX"},
                    "limit": {"type": "integer", "default": 3},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_item_price_summary",
            "description": "Obtiene precios en vivo de Subasta para un item_id y ruleset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer", "description": "ID numérico del ítem."},
                    "ruleset": {
                        "type": "string",
                        "enum": ["normal", "pvp", "rp", "rp_pvp"],
                        "default": "normal",
                    },
                },
                "required": ["item_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_forever_db",
            "description": "Busca NPCs, misiones, recetas o ítems en Azeroth DB (WoW: Forever).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Nombre a buscar."},
                    "locale": {"type": "string", "enum": ["esES", "enUS"], "default": "esES"},
                    "limit": {"type": "integer", "default": 6},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_forever_entity",
            "description": "Obtiene el detalle real (.md) de una ficha de Azeroth DB por path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path o URL devuelto por search_forever_db.",
                    },
                },
                "required": ["path"],
            },
        },
    },
]


@dataclass
class ChatResponse:
    reply: str
    intent: str
    sources: list[dict[str, str]] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "reply": self.reply,
            "intent": self.intent,
            "sources": self.sources,
            "data": self.data,
        }


def _call_deepseek(
        messages: list[dict[str, Any]],
        *,
        api_key: str,
        model: str,
        tools: list[dict[str, Any]] | None = None,
        timeout_s: float = 30.0,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        DEEPSEEK_API_URL,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        parsed: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
        return parsed


def _collect_sources(tool_name: str, result: dict[str, Any]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    if not result.get("ok"):
        return found
    data = result.get("data", {})
    if not isinstance(data, dict):
        return found

    if tool_name == "search_forever_db":
        for key in ("entries", "results", "items", "entities", "matches"):
            val = data.get(key)
            if isinstance(val, list):
                for entry in val[:3]:
                    if not isinstance(entry, dict):
                        continue
                    url = entry.get("url")
                    if not (isinstance(url, str) and url.startswith("http")):
                        path = entry.get("path")
                        url = (
                            f"https://azeroth.wiki{path}"
                            if isinstance(path, str) and path.startswith("/")
                            else ""
                        )
                    if url:
                        name = str(entry.get("name") or entry.get("title") or "Ficha")
                        kind = str(entry.get("kind") or entry.get("type") or "db").upper()
                        found.append({"label": f"{kind}: {name}", "url": url})
                break
    elif tool_name == "get_forever_entity":
        url = data.get("url")
        if isinstance(url, str) and url.startswith("http"):
            found.append({"label": "Ficha Azeroth DB", "url": url})
    return found


class ChatOrchestrator:
    def __init__(self, ah_client: BlizzardForeverAuctionClient) -> None:
        self.ah_client = ah_client
        self.api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        self.model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"
        self.history: list[dict[str, Any]] = []

    def clear_history(self) -> None:
        """Clear conversation history for the current session."""
        self.history.clear()

    def _run_tool(self, name: str, args: dict[str, Any], ruleset: str) -> dict[str, Any]:
        if name == "get_raid_guide":
            q = str(args.get("query", "")).casefold()
            for raid in RAID_GUIDES.values():
                if any(alias in q for alias in raid["aliases"]):
                    return {"ok": True, "raid": raid["title"], "bosses": raid["bosses"]}
                for boss in raid["bosses"]:
                    if boss["name"].casefold() in q:
                        return {"ok": True, "raid": raid["title"], "bosses": [boss]}
            return {
                "ok": False,
                "message": "No tengo guía local para esa banda o jefe.",
            }
        if name == "search_items_by_name":
            return self.ah_client.search_items_by_name(
                str(args.get("query", "")),
                locale=str(args.get("locale", "es_MX")),
                limit=int(args.get("limit", 3)),
            )
        if name == "get_item_price_summary":
            return self.ah_client.get_item_price_summary(
                int(args.get("item_id", 0)),
                str(args.get("ruleset") or ruleset),
            )
        if name == "search_forever_db":
            return search_forever_db_tool(args)
        if name == "get_forever_entity":
            return get_forever_entity_tool(args)
        return {"ok": False, "error_code": "unknown_tool", "message": f"Tool desconocida: {name}"}

    def handle_message(self, message: str, ruleset: str = "normal") -> ChatResponse:
        msg = (message or "").strip()
        if not msg:
            return ChatResponse(
                reply="Escribe tu pregunta sobre WoW: Forever.",
                intent="empty",
            )

        if not self.api_key:
            return ChatResponse(
                reply=(
                    "Falta `DEEPSEEK_API_KEY` en tu entorno (`.env`). "
                    "Agrégala y reinicia el servidor."
                ),
                intent="config_error",
            )

        system_msg = {
            "role": "system",
            "content": f"{SYSTEM_PROMPT}\nRuleset actual del usuario: {ruleset}.",
        }
        messages: list[dict[str, Any]] = [
            system_msg,
            *self.history[-12:],
            {"role": "user", "content": msg},
        ]

        sources: list[dict[str, str]] = []
        seen_urls: set[str] = set()

        try:
            for _ in range(8):
                resp = _call_deepseek(
                    messages,
                    api_key=self.api_key,
                    model=self.model,
                    tools=TOOLS_SPEC,
                )
                choice = (resp.get("choices") or [{}])[0]
                assistant_msg = choice.get("message", {})
                tool_calls = assistant_msg.get("tool_calls") or []

                if not tool_calls:
                    final_reply = str(assistant_msg.get("content") or "").strip()
                    if not final_reply:
                        final_reply = "No recibí respuesta de texto del modelo."
                    self.history.append({"role": "user", "content": msg})
                    self.history.append({"role": "assistant", "content": final_reply})
                    return ChatResponse(
                        reply=final_reply,
                        intent="ai_chat",
                        sources=sources,
                    )

                messages.append(assistant_msg)
                for call in tool_calls:
                    fn = call.get("function", {})
                    fn_name = str(fn.get("name", ""))
                    raw_args = fn.get("arguments", "{}")
                    try:
                        parsed_args = (
                            json.loads(raw_args)
                            if isinstance(raw_args, str)
                            else raw_args
                        )
                    except json.JSONDecodeError:
                        parsed_args = {}

                    tool_result = self._run_tool(fn_name, parsed_args, ruleset)
                    for src in _collect_sources(fn_name, tool_result):
                        if src["url"] not in seen_urls:
                            seen_urls.add(src["url"])
                            sources.append(src)

                    if isinstance(tool_result.get("data"), dict) and isinstance(
                            tool_result["data"].get("markdown"), str
                    ):
                        tool_result = {
                            **tool_result,
                            "data": {
                                **tool_result["data"],
                                "markdown": tool_result["data"]["markdown"][:10000],
                            },
                        }

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id", ""),
                            "content": json.dumps(tool_result, ensure_ascii=False),
                        }
                    )

            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Con la información ya obtenida, redacta ahora la respuesta final "
                        "sin hacer más llamadas a herramientas."
                    ),
                }
            )
            final_resp = _call_deepseek(
                messages,
                api_key=self.api_key,
                model=self.model,
                tools=None,
            )
            final_choice = (final_resp.get("choices") or [{}])[0]
            final_reply = str((final_choice.get("message") or {}).get("content") or "").strip()
            if not final_reply:
                final_reply = "No encontré suficiente información para cerrar la respuesta."
            self.history.append({"role": "user", "content": msg})
            self.history.append({"role": "assistant", "content": final_reply})
            return ChatResponse(reply=final_reply, intent="ai_chat", sources=sources)

        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            return ChatResponse(
                reply=f"Error al consultar DeepSeek: {type(exc).__name__}: {exc}",
                intent="error",
            )