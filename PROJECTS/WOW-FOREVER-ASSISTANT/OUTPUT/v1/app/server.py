"""Local HTTP server for the WoW Forever Assistant (stdlib only)."""

import json
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[4]
PROJECT_ROOT = REPO_ROOT / "PROJECTS" / "WOW-FOREVER-ASSISTANT"
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager  # noqa: E402
from wow_forever_factory.harness.paths import PathResolver  # noqa: E402
from wow_forever_factory.harness.runner import Harness, NodeSpec, ToolSpec  # noqa: E402
from wow_forever_factory.harness.trace import TraceWriter  # noqa: E402
from wow_forever_factory.runtime.assistant import (  # noqa: E402
    handle_local_request,
    run_asistente_node,
    run_especificador_node,
)
from wow_forever_factory.tools.economy import calc_craft_cost_tool  # noqa: E402
from wow_forever_factory.tools.rag import (  # noqa: E402
    CorpusIndex,
    make_build_index_tool,
    make_retrieve_tool,
)

WORKSPACE_DIR = PROJECT_ROOT / "WORK" / "server"
INDEX_FILE = WORKSPACE_DIR / "index" / "corpus_index.json"
TRACE_DIR = WORKSPACE_DIR / "TRACE"


def _load_agent_tools(agent_id: str) -> tuple[str, ...]:
    card = json.loads((REPO_ROOT / "FACTORY" / "agents" / f"{agent_id}.json").read_text("utf-8"))
    return tuple(str(name) for name in card["allowed_tools"])


def _build_tool_specs() -> dict[str, ToolSpec]:
    return {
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


def ensure_index_ready() -> None:
    """Build the verified corpus index once before serving queries."""
    if INDEX_FILE.is_file():
        return
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    paths = PathResolver(project_root=PROJECT_ROOT, factory_root=REPO_ROOT / "FACTORY")
    trace = TraceWriter(TRACE_DIR / "startup-context.jsonl", run_id="RUN-SERVER-CONTEXT")
    harness = Harness(
        paths=paths,
        budget=BudgetManager(BudgetLimits(turns=4, tool_calls=8, wall_clock_s=60.0, cost_usd=1.0)),
        trace=trace,
        tools=_build_tool_specs(),
    )
    notes_rel = "INPUT/raw/notas_cliente.md"
    notes_text = (PROJECT_ROOT / notes_rel).read_text(encoding="utf-8")
    res = harness.run(
        NodeSpec(
            name="especificador",
            phase="context",
            handler=run_especificador_node,
            allowed_tools=_load_agent_tools("especificador"),
            estimated_turns=1,
            estimated_tool_calls=1,
        ),
        {"notes_source": notes_rel, "notes_text": notes_text},
    )
    if not res.ok:
        raise RuntimeError(f"No se pudo construir el índice inicial: {res.error_message}")


def answer_question(question: str, fecha_consulta: str = "2026-10-15") -> dict[str, Any]:
    """Run one user question through Harness and the asistente node."""
    ensure_index_ready()
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    paths = PathResolver(project_root=PROJECT_ROOT, factory_root=REPO_ROOT / "FACTORY")
    trace = TraceWriter(TRACE_DIR / "requests.jsonl", run_id="RUN-SERVER-ASK")
    harness = Harness(
        paths=paths,
        budget=BudgetManager(BudgetLimits(turns=6, tool_calls=12, wall_clock_s=60.0, cost_usd=1.0)),
        trace=trace,
        tools=_build_tool_specs(),
    )
    res = harness.run(
        NodeSpec(
            name="asistente",
            phase="serve",
            handler=run_asistente_node,
            allowed_tools=_load_agent_tools("asistente"),
            estimated_turns=1,
            estimated_tool_calls=2,
        ),
        {"question": question, "fecha_consulta": fecha_consulta},
    )
    if not res.ok:
        raise RuntimeError(f"Error ejecutando asistente: {res.error_message}")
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
        fecha_consulta = str(payload.get("fecha_consulta", "2026-10-15")).strip()
        if not question:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "error": "missing_question"},
            )
            return

        response = answer_question(question, fecha_consulta=fecha_consulta)
        self._send_json(HTTPStatus.OK, response)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    """Start the local server bound strictly to 127.0.0.1:8000."""
    ensure_index_ready()
    host, port = "127.0.0.1", 8000
    server = ThreadingHTTPServer((host, port), AssistantRequestHandler)
    print(f"WoW Forever Assistant escuchando en http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
