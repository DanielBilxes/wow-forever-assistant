from __future__ import annotations

import json
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from wow_forever_factory.tools.azeroth_db import search_forever_db_tool
from wow_forever_factory.tools.blizzard_ah import BlizzardForeverAuctionClient
from wow_forever_factory.web.chat_orchestrator import ChatOrchestrator

STATIC_DIR = Path(__file__).resolve().parent
ASSETS_DIR = (STATIC_DIR / "static").resolve()
INDEX_HTML = STATIC_DIR / "index.html"


def create_handler(client: BlizzardForeverAuctionClient) -> type[BaseHTTPRequestHandler]:
    orchestrator = ChatOrchestrator(client)

    class WebUIHandler(BaseHTTPRequestHandler):
        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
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
                    {"ok": False, "error_code": "not_found", "message": "Archivo no encontrado."},
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            content_type, _ = mimetypes.guess_type(target.name)
            body = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)

            if parsed.path in ("/", "/index.html"):
                self._send_html(INDEX_HTML.read_text(encoding="utf-8"))
                return

            if parsed.path.startswith("/static/"):
                rel_path = parsed.path.removeprefix("/static/")
                self._send_static(rel_path)
                return

            if parsed.path == "/api/items":
                query = (params.get("q") or [""])[0].strip()
                locale = (params.get("locale") or ["es_MX"])[0].strip() or "es_MX"
                if not query:
                    self._send_json(
                        {
                            "ok": False,
                            "error_code": "empty_query",
                            "message": "Ingresa un nombre de ítem.",
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                result = client.search_items_by_name(query, locale=locale)
                self._send_json(result)
                return

            if parsed.path == "/api/price":
                raw_item_id = (params.get("item_id") or [""])[0].strip()
                ruleset = (params.get("ruleset") or ["normal"])[0].strip()
                if not raw_item_id.isdigit():
                    self._send_json(
                        {
                            "ok": False,
                            "error_code": "invalid_item_id",
                            "message": "item_id debe ser un número entero.",
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                result = client.get_item_price_summary(int(raw_item_id), ruleset)
                self._send_json(result)
                return

            if parsed.path == "/api/search":
                query = (params.get("q") or [""])[0].strip()
                locale = (params.get("locale") or ["esES"])[0].strip() or "esES"
                if not query:
                    self._send_json(
                        {
                            "ok": False,
                            "error_code": "empty_query",
                            "message": "Ingresa un término de búsqueda.",
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                result = search_forever_db_tool({"query": query, "locale": locale})
                self._send_json(result)
                return

            self._send_json(
                {"ok": False, "error_code": "not_found", "message": "Ruta no encontrada."},
                status=HTTPStatus.NOT_FOUND,
            )

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/chat":
                self._send_json(
                    {"ok": False, "error_code": "not_found", "message": "Ruta no encontrada."},
                    status=HTTPStatus.NOT_FOUND,
                )
                return

            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length) if content_length > 0 else b"{}"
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

            message = str(payload.get("message", "")).strip()
            ruleset = str(payload.get("ruleset", "normal")).strip() or "normal"
            try:
                result = orchestrator.handle_message(message=message, ruleset=ruleset)
                self._send_json(result.to_dict())
            except Exception as exc:
                self._send_json(
                    {
                        "ok": False,
                        "error_code": "internal_error",
                        "message": f"{type(exc).__name__}: {exc}",
                    },
                    status=HTTPStatus.INTERNAL_SERVER_ERROR,
                )

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[web] {self.address_string()} - {format % args}")

    return WebUIHandler


def main() -> None:
    host = os.getenv("WOW_FOREVER_WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WOW_FOREVER_WEB_PORT", "8000"))
    client = BlizzardForeverAuctionClient()
    server = ThreadingHTTPServer((host, port), create_handler(client))
    print(f"WoW: Forever Assistant Web UI -> http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
