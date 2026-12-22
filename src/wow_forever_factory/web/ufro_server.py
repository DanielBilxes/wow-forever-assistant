from __future__ import annotations

import json
import mimetypes
import os
import threading
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from jsonschema import Draft202012Validator, FormatChecker

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager
from wow_forever_factory.harness.paths import PathResolver
from wow_forever_factory.harness.runner import Harness, NodeSpec, ToolSpec
from wow_forever_factory.harness.trace import TraceWriter
from wow_forever_factory.runtime.assistant import (
    UFRO_DOMAIN,
    redact_user_pii,
    run_asistente_node,
)
from wow_forever_factory.tools.rag import (
    CorpusIndex,
    build_index,
    make_retrieve_tool,
)

STATIC_DIR = Path(__file__).resolve().parent
ASSETS_DIR = (STATIC_DIR / "static").resolve()
INDEX_HTML = STATIC_DIR / "ufro_index.html"
SQUARE_LOGO_CANDIDATES = (
    "ufro-logo.jpg",
    "ufro-logo.png",
    "ufro-logo.svg",
    "ufro.jpg",
    "ufro.png",
    "ufro.svg",
)
HORIZONTAL_LOGO_CANDIDATES = (
    "logo-ufro-2.png",
    "logo-ufro-2.jpg",
    "logo-ufro-2.svg",
    "ufro-logo-horizontal.png",
    "ufro-logo-horizontal.svg",
)
DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]
MAX_BODY_BYTES = 65_536


class UfroAssistantService:
    """Harness-gated RAG service for UFRO undergraduate regulations."""

    def __init__(self, repo_root: Path = DEFAULT_REPO_ROOT) -> None:
        self.repo_root = repo_root.resolve(strict=True)
        self.project_root = (
            self.repo_root / "PROJECTS" / "UFRO-ASSISTANT"
        ).resolve(strict=True)
        self.factory_root = (self.repo_root / "FACTORY").resolve(strict=True)
        self.index_file = (
            self.project_root / "WORK" / "index" / "corpus_index.json"
        )
        self.trace_file = self.project_root / "TRACE" / "ufro-chat.jsonl"
        self.trace_file.parent.mkdir(parents=True, exist_ok=True)

        if not self.index_file.is_file():
            self.index_file.parent.mkdir(parents=True, exist_ok=True)
            build_index(
                self.project_root,
                manifest_rel="INPUT/manifests/corpus_manifest.json",
                output_path=self.index_file,
            )

        agent_cfg = json.loads(
            (self.factory_root / "agents" / "asistente_ufro.json").read_text(
                encoding="utf-8"
            )
        )
        self.allowed_tools = tuple(str(t) for t in agent_cfg["allowed_tools"])
        schema = json.loads(
            (self.repo_root / "schemas" / "respuesta.json").read_text(
                encoding="utf-8"
            )
        )
        self.schema_validator = Draft202012Validator(
            schema, format_checker=FormatChecker()
        )
        self.paths = PathResolver(
            project_root=self.project_root,
            factory_root=self.factory_root,
        )
        self.tool_specs = {
            "retrieve": ToolSpec(
                name="retrieve",
                handler=make_retrieve_tool(
                    lambda: CorpusIndex.load(self.index_file)
                ),
                max_response_chars=16_000,
            ),
        }
        self._trace_lock = threading.Lock()
        self._trace = TraceWriter(self.trace_file, run_id="UFRO-WEB")

    def _find_asset(self, candidates: tuple[str, ...]) -> str | None:
        for name in candidates:
            candidate = (ASSETS_DIR / name).resolve()
            if candidate.is_file() and ASSETS_DIR in candidate.parents:
                return f"/static/{name}"
        return None

    def health(self) -> dict[str, Any]:
        idx = CorpusIndex.load(self.index_file)
        return {
            "ok": True,
            "status": "ready",
            "project_id": idx.project_id,
            "authoritative_docs": list(idx.authoritative_docs),
            "authoritative_sections": len(idx.chunks),
            "excluded_docs": list(idx.excluded_docs),
            "default_fecha_consulta": UFRO_DOMAIN.default_fecha_consulta,
            "logo_url": self._find_asset(SQUARE_LOGO_CANDIDATES)
            or self._find_asset(HORIZONTAL_LOGO_CANDIDATES),
            "logo_square_url": self._find_asset(SQUARE_LOGO_CANDIDATES),
            "logo_horizontal_url": self._find_asset(HORIZONTAL_LOGO_CANDIDATES),
        }

    def ask(
        self,
        message: str,
        fecha_consulta: str | None = None,
    ) -> dict[str, Any]:
        clean_date = (
            (fecha_consulta or "").strip()
            or UFRO_DOMAIN.default_fecha_consulta
        )
        date.fromisoformat(clean_date)
        safe_question = redact_user_pii(message.strip())

        budget = BudgetManager(
            BudgetLimits(
                turns=4,
                tool_calls=8,
                wall_clock_s=60.0,
                cost_usd=0.05,
            )
        )
        node = NodeSpec(
            name="asistente_ufro",
            phase="serve",
            handler=lambda ctx, st: run_asistente_node(
                ctx, st, domain=UFRO_DOMAIN
            ),
            allowed_tools=self.allowed_tools,
            estimated_turns=1,
        )
        state = {
            "domain": UFRO_DOMAIN.domain_id,
            "question": safe_question,
            "fecha_consulta": clean_date,
        }
        with self._trace_lock:
            harness = Harness(
                paths=self.paths,
                budget=budget,
                trace=self._trace,
                tools=self.tool_specs,
            )
            result = harness.run(node, state)

        if not result.ok:
            raise RuntimeError(result.error_message or result.status)

        errors = list(self.schema_validator.iter_errors(result.output))
        if errors:
            raise ValueError(
                f"Salida inválida según respuesta.json: {errors[0].message}"
            )
        return result.output


def create_handler(service: UfroAssistantService) -> type[BaseHTTPRequestHandler]:
    class UfroWebHandler(BaseHTTPRequestHandler):
        def _send_json(
            self,
            payload: dict[str, Any],
            status: int = HTTPStatus.OK,
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, html: str, status: int = HTTPStatus.OK) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_static(self, rel_path: str) -> None:
            target = (ASSETS_DIR / rel_path).resolve()
            if not target.is_file() or ASSETS_DIR not in target.parents:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "not_found",
                        "message": "Archivo no encontrado.",
                    },
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            if target.suffix.lower() == ".svg":
                content_type = "image/svg+xml"
            else:
                content_type, _ = mimetypes.guess_type(target.name)
            body = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header(
                "Content-Type", content_type or "application/octet-stream"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self._send_html(INDEX_HTML.read_text(encoding="utf-8"))
                return
            if parsed.path.startswith("/static/"):
                rel = unquote(parsed.path.removeprefix("/static/"))
                self._send_static(rel)
                return
            if parsed.path == "/health":
                self._send_json(service.health())
                return
            self._send_json(
                {
                    "ok": False,
                    "error_code": "not_found",
                    "message": "Ruta no encontrada.",
                },
                status=HTTPStatus.NOT_FOUND,
            )

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/chat":
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "not_found",
                        "message": "Ruta no encontrada.",
                    },
                    status=HTTPStatus.NOT_FOUND,
                )
                return

            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "invalid_length",
                        "message": "Content-Length inválido.",
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            if content_length < 0 or content_length > MAX_BODY_BYTES:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "payload_too_large",
                        "message": "El cuerpo excede el tamaño permitido.",
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            raw_body = (
                self.rfile.read(content_length) if content_length > 0 else b"{}"
            )
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "invalid_json",
                        "message": "El cuerpo JSON no es válido.",
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            if not isinstance(payload, dict):
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "invalid_json",
                        "message": "Se esperaba un objeto JSON.",
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            message = str(payload.get("message", "")).strip()
            if not message:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "empty_message",
                        "message": "Ingresa una consulta.",
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return

            raw_date = payload.get("fecha_consulta")
            fecha_consulta = str(raw_date).strip() if raw_date else None
            try:
                output = service.ask(message, fecha_consulta=fecha_consulta)
            except ValueError as exc:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "invalid_date",
                        "message": f"Fecha inválida (usa YYYY-MM-DD): {exc}",
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            except Exception as exc:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "internal_error",
                        "message": f"{type(exc).__name__}: {exc}",
                    },
                    status=HTTPStatus.INTERNAL_SERVER_ERROR,
                )
                return

            self._send_json(output)

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[ufro-web] {self.address_string()} - {format % args}")

    return UfroWebHandler


def main() -> None:
    repo_root = Path(os.getenv("UFRO_REPO_ROOT", str(DEFAULT_REPO_ROOT)))
    host = os.getenv("UFRO_WEB_HOST", "127.0.0.1")
    port = int(os.getenv("UFRO_WEB_PORT", "8001"))
    service = UfroAssistantService(repo_root=repo_root)
    server = ThreadingHTTPServer((host, port), create_handler(service))
    print(f"UFRO Assistant Web UI -> http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor UFRO detenido.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
