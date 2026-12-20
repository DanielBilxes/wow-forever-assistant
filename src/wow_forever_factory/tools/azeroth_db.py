"""Live read-only client for the Azeroth DB MCP endpoint (WoW: Forever only)."""

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

DEFAULT_MCP_URL = "https://azeroth.wiki/api/mcp"
DEFAULT_WEB_BASE_URL = "https://azeroth.wiki"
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


def _build_md_url(path_or_url: str) -> tuple[str, str]:
    """Return (page_url_without_md, markdown_url_with_md) on azeroth.wiki."""
    raw = path_or_url.strip()
    if raw.startswith("https://wowdb.wiki"):
        raw = raw.replace("https://wowdb.wiki", DEFAULT_WEB_BASE_URL, 1)
    if raw.startswith("http"):
        page_url = raw[:-3] if raw.endswith(".md") else raw
    else:
        clean_path = raw if raw.startswith("/") else f"/{raw}"
        clean_path = clean_path[:-3] if clean_path.endswith(".md") else clean_path
        page_url = f"{DEFAULT_WEB_BASE_URL}{clean_path}"
    return page_url, f"{page_url}.md"


def fetch_forever_markdown(
        path_or_url: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Fetch the clean Markdown representation of an azeroth.wiki page."""
    page_url, md_url = _build_md_url(path_or_url)
    req = urllib.request.Request(
        md_url,
        headers={
            "Accept": "text/markdown, text/plain;q=0.9, */*;q=0.8",
            "User-Agent": "Mozilla/5.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            text = resp.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return _error(
            "markdown_fetch_error",
            f"{type(exc).__name__}: {exc}",
            f"No se pudo leer {md_url}.",
        )
    return {
        "ok": True,
        "tool": "get_entity_md",
        "data": {"url": page_url, "markdown_url": md_url, "markdown": text},
    }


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

    clean_path = raw_path.strip()

    # Priorizar el .md directo de azeroth.wiki (evita el HTTP 403 del MCP)
    md_res = fetch_forever_markdown(clean_path)
    if md_res.get("ok"):
        return md_res

    mcp_args: dict[str, Any] = {"path": clean_path}
    field = args.get("field")
    if isinstance(field, str) and field.strip():
        mcp_args["field"] = field.strip()

    return call_mcp_tool("get_entity", mcp_args)