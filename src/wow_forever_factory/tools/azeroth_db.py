"""Live read-only client for the Azeroth DB MCP endpoint (WoW: Forever only)."""

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

DEFAULT_MCP_URL = "https://azeroth.wiki/api/mcp"
DEFAULT_TIMEOUT_S = 10.0


def _error(error_code: str, message: str, suggestion: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": error_code,
        "message": message,
        "suggestion": suggestion,
    }


def _mcp_rpc(
    method: str,
    params: Mapping[str, Any],
    *,
    endpoint: str = DEFAULT_MCP_URL,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Send a single JSON-RPC 2.0 POST request to Azeroth DB MCP."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": dict(params),
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "wow-forever-assistant/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw_text = resp.read().decode("utf-8")

    stripped = raw_text.strip()
    if stripped.startswith("data:") or "\ndata:" in stripped:
        for line in stripped.splitlines():
            if line.startswith("data:"):
                candidate = line[5:].strip()
                if candidate:
                    parsed: dict[str, Any] = json.loads(candidate)
                    return parsed
    result: dict[str, Any] = json.loads(stripped)
    return result


def _extract_mcp_json(result: Mapping[str, Any]) -> dict[str, Any]:
    """Parse the JSON payload inside result.content[0].text returned by Azeroth DB."""
    content = result.get("content")
    if isinstance(content, list) and content:
        first = content[0]
        if isinstance(first, dict) and isinstance(first.get("text"), str):
            try:
                parsed: dict[str, Any] = json.loads(first["text"])
                return parsed
            except json.JSONDecodeError:
                return {"raw_text": first["text"]}
    return dict(result)


def list_mcp_tools(
    *,
    endpoint: str = DEFAULT_MCP_URL,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Discover the exact tool names and input schemas exposed by Azeroth DB MCP."""
    try:
        resp = _mcp_rpc("tools/list", {}, endpoint=endpoint, timeout_s=timeout_s)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        return _error(
            "mcp_connection_error",
            f"{type(exc).__name__}: {exc}",
            "Verifica conexión a internet o disponibilidad de https://azeroth.wiki/api/mcp.",
        )
    if "error" in resp:
        return _error(
            "mcp_rpc_error",
            str(resp["error"]),
            "Revisa el formato de solicitud enviado al endpoint MCP.",
        )
    tools = resp.get("result", {}).get("tools", [])
    return {"ok": True, "tools": tools}


def call_mcp_tool(
    tool_name: str,
    arguments: Mapping[str, Any],
    *,
    endpoint: str = DEFAULT_MCP_URL,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Invoke a named read-only tool on Azeroth DB MCP."""
    clean_name = tool_name.strip()
    if not clean_name:
        return _error(
            "invalid_tool_name",
            "Falta el nombre de herramienta MCP.",
            "Usa list_mcp_tools() para ver los nombres disponibles.",
        )
    try:
        resp = _mcp_rpc(
            "tools/call",
            {"name": clean_name, "arguments": dict(arguments)},
            endpoint=endpoint,
            timeout_s=timeout_s,
        )
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
        return _error(
            "mcp_connection_error",
            f"{type(exc).__name__}: {exc}",
            "Verifica conexión a internet o intenta nuevamente en unos segundos.",
        )
    if "error" in resp:
        return _error(
            "mcp_rpc_error",
            str(resp["error"]),
            "Verifica los argumentos requeridos por esa herramienta en list_mcp_tools().",
        )
    raw_result = resp.get("result", {})
    return {
        "ok": True,
        "tool": clean_name,
        "data": _extract_mcp_json(raw_result) if isinstance(raw_result, Mapping) else {},
    }


def search_forever_db_tool(args: Mapping[str, Any]) -> dict[str, Any]:
    """Harness ToolSpec adapter for searching WoW: Forever entities via Azeroth DB."""
    raw_query = args.get("query")
    if not isinstance(raw_query, str) or not raw_query.strip():
        return _error(
            "invalid_query",
            "Falta 'query' o no es un texto válido.",
            "Envía el nombre del ítem, receta, misión o hechizo de WoW: Forever.",
        )

    locale = str(args.get("locale", "esES")).strip() or "esES"
    mcp_args: dict[str, Any] = {"query": raw_query.strip(), "locale": locale}
    kind = args.get("kind")
    if isinstance(kind, str) and kind.strip():
        mcp_args["kind"] = kind.strip()
    limit = args.get("limit")
    if isinstance(limit, int) and 1 <= limit <= 48:
        mcp_args["limit"] = limit

    return call_mcp_tool("search", mcp_args)


def get_forever_entity_tool(args: Mapping[str, Any]) -> dict[str, Any]:
    """Harness ToolSpec adapter for fetching a WoW: Forever entity by path or URL."""
    raw_path = args.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return _error(
            "invalid_path",
            "Falta 'path' o no es un texto válido.",
            "Usa el 'path' o 'url' exacto que devolvió search_forever_db.",
        )

    mcp_args: dict[str, Any] = {"path": raw_path.strip()}
    field = args.get("field")
    if isinstance(field, str) and field.strip():
        mcp_args["field"] = field.strip()

    return call_mcp_tool("get_entity", mcp_args)
