"""Local HTTP server for the WoW Forever Assistant (stdlib only)."""

import json
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[5]
PROJECT_ROOT = REPO_ROOT / "PROJECTS" / "WOW-FOREVER-ASSISTANT"
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager  # noqa: E402
from wow_forever_factory.harness.paths import PathResolver  # noqa: E402
from wow_forever_factory.harness.runner import Harness, NodeSpec, ToolSpec  # noqa: E402
from wow_forever_factory.harness.trace import TraceWriter  # noqa: E402
from wow_forever_factory.runtime.assistant import handle_local_request  # noqa: E402
from wow_forever_factory.tools.azeroth_db import search_forever_db_tool  # noqa: E402
from wow_forever_factory.tools.blizzard_ah import make_auction_price_tool  # noqa: E402
from wow_forever_factory.tools.economy import calc_craft_cost_tool  # noqa: E402
from wow_forever_factory.tools.rag import (  # noqa: E402
    CorpusIndex,
    make_build_index_tool,
    make_retrieve_tool,
)

WORKSPACE_DIR = PROJECT_ROOT / "WORK" / "server"
INDEX_FILE = WORKSPACE_DIR / "index" / "corpus_index.json"
TRACE_DIR = WORKSPACE_DIR / "TRACE"

NOT_FOUND_MESSAGE = (
    "No existe tal información en WoW: Forever (puede pertenecer a otra expansión)."
)


def _build_tool_specs() -> dict[str, ToolSpec]:
    return {
        "search_forever_db": ToolSpec(
            name="search_forever_db",
            handler=search_forever_db_tool,
        ),
        "get_auction_price": ToolSpec(
            name="get_auction_price",
            handler=make_auction_price_tool(),
        ),
        "build_index": ToolSpec(
            name="build_index",
            handler=make_build_index_tool(PROJECT_ROOT, output_path=INDEX_FILE),
        ),
        "retrieve": ToolSpec(
            name="retrieve",
            handler=make_retrieve_tool(lambda: CorpusIndex.load(INDEX_FILE)),
        ),
        "calc_craft_cost": ToolSpec(
            name="calc_craft_cost",
            handler=calc_craft_cost_tool,
        ),
    }


def _run_live_asistente(ctx: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Answer strictly using live WoW: Forever sources; abstain otherwise."""
    query = str(payload.get("question", "")).strip()
    locale = str(payload.get("locale", "esES")).strip() or "esES"
    ruleset = str(payload.get("ruleset", "")).strip()
    item_id = payload.get("item_id")

    tools_used: list[dict[str, Any]] = []

    search_out = ctx.call_tool(
        "search_forever_db",
        {"query": query, "locale": locale},
    )
    tools_used.append(
        {"name": "search_forever_db", "input": {"query": query, "locale": locale}, "output": search_out}
    )

    entries = search_out.get("data", {}).get("entries", []) if search_out.get("ok") else []
    if not entries:
        return {
            "status": "not_answerable",
            "answer": NOT_FOUND_MESSAGE,
            "citations": [],
            "tools_used": tools_used,
            "clarifying_question": None,
        }

    top = entries[0]
    answer = (
        f"Encontrado en WoW: Forever: {top.get('name')} "
        f"(tipo: {top.get('kind')}, fuente: {top.get('url')})."
    )
    citations = [
        {
            "source": "azeroth.wiki",
            "path": top.get("path"),
            "url": top.get("url"),
        }
    ]

    if ruleset and isinstance(item_id, int) and item_id > 0:
        ah_out = ctx.call_tool(
            "get_auction_price",
            {"item_id": item_id, "ruleset": ruleset},
        )
        tools_used.append(
            {"name": "get_auction_price", "input": {"item_id": item_id, "ruleset": ruleset}, "output": ah_out}
        )
        if ah_out.get("ok") and ah_out.get("found"):
            answer += (
                f" Subasta en '{ah_out['ruleset']}': mínimo {ah_out['min_buyout_formatted']}, "
                f"promedio {ah_out['avg_buyout_formatted']} ({ah_out['total_quantity']} unidades)."
            )
        elif not ah_out.get("ok"):
            answer += f" (Subasta no disponible: {ah_out.get('message')})"

    return {
        "status": "answered",
        "answer": answer,
        "citations": citations,
        "tools_used": tools_used,
        "clarifying_question": None,
    }


def answer_question(
    question: str,
    *,
    locale: str = "esES",
    ruleset: str = "",
    item_id: int | None = None,
) -> dict[str, Any]:
    """Run one user question through Harness against live WoW: Forever APIs."""
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    paths = PathResolver(project_root=PROJECT_ROOT, factory_root=REPO_ROOT / "FACTORY")
    trace = TraceWriter(TRACE_DIR / "requests.jsonl", run_id="RUN-SERVER-LIVE")
    harness = Harness(
        paths=paths,
        budget=BudgetManager(BudgetLimits(turns=4, tool_calls=6, wall_clock_s=30.0, cost_usd=1.0)),
        trace=trace,
        tools=_build_tool_specs(),
    )
    res = harness.run(
        NodeSpec(
            name="asistente_live",
            phase="serve",
            handler=_run_live_asistente,
            allowed_tools=("search_forever_db", "get_auction_price"),
            estimated_turns=1,
            estimated_tool_calls=2,
        ),
        {
            "question": question,
            "locale": locale,
            "ruleset": ruleset,
            "item_id": item_id,
        },
    )
    if not res.ok:
        raise RuntimeError(f"Error ejecutando asistente_live: {res.error_message}")
    return dict(res.output)


class AssistantRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler exposing GET /health and POST /ask, returning 404 elsewhere."""

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        status_code, body = handle_local_request("GET", self.path)
        self._send_json(status_code, body)

    def do_POST(self) -> None:  # noqa: N802
        clean_path = self.path.split("?", 1)[0].strip()
        if clean_path != "/ask":
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "not_found"})
            return

        length_header = self.headers.get("Content-Length", "0")
        try:
            content_length = int(length_header)
            if content_length <= 0 or content_length > 16_384:
                raise ValueError("content_length")
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("body_not_object")
        except (ValueError, json.JSONDecodeError):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "invalid_json_body"},
            )
            return

        question = str(payload.get("question", "")).strip()
        if not question:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "missing_question"},
            )
            return

        locale = str(payload.get("locale", "esES")).strip() or "esES"
        ruleset = str(payload.get("ruleset", "")).strip()
        raw_item_id = payload.get("item_id")
        item_id = raw_item_id if isinstance(raw_item_id, int) and not isinstance(raw_item_id, bool) else None

        response = answer_question(
            question,
            locale=locale,
            ruleset=ruleset,
            item_id=item_id,
        )
        self._send_json(HTTPStatus.OK, response)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    """Start the local server bound strictly to 127.0.0.1:8000."""
    host, port = "127.0.0.1", 8000
    server = ThreadingHTTPServer((host, port), AssistantRequestHandler)
    print(f"WoW Forever Assistant (live) escuchando en http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
