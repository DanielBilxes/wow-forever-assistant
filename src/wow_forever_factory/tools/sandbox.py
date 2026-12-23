"""Sandboxed WORK/ filesystem tool using PathResolver."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from wow_forever_factory.harness.paths import PathResolver


def make_fs_work_tool(
    resolver: PathResolver,
) -> Callable[[Mapping[str, Any]], dict[str, Any]]:
    """Build a `fs_work` tool handler restricted to project WORK/."""

    def handler(arguments: Mapping[str, Any]) -> dict[str, Any]:
        action = str(arguments.get("action", "")).strip().lower()
        raw_path = str(arguments.get("path", "")).strip()
        if not raw_path:
            return {
                "ok": False,
                "error_code": "missing_path",
                "message": "Se requiere el parámetro 'path'.",
            }
        if not raw_path.startswith("WORK/") and raw_path != "WORK":
            raw_path = f"WORK/{raw_path.lstrip('/')}"

        if action == "read":
            resolved = resolver.resolve(raw_path, mode="read")
            if not resolved.ok or resolved.resolved_path is None:
                return {
                    "ok": False,
                    "error_code": resolved.error_code or "path_denied",
                    "message": resolved.message or "Ruta denegada.",
                }
            if not resolved.resolved_path.is_file():
                return {
                    "ok": False,
                    "error_code": "not_found",
                    "message": f"Archivo no encontrado: {raw_path}",
                }
            return {
                "ok": True,
                "path": raw_path,
                "content": resolved.resolved_path.read_text(encoding="utf-8"),
            }

        if action == "write":
            content = arguments.get("content")
            if not isinstance(content, str):
                return {
                    "ok": False,
                    "error_code": "invalid_content",
                    "message": "El parámetro 'content' debe ser texto.",
                }
            resolved = resolver.resolve(raw_path, mode="write")
            if not resolved.ok or resolved.resolved_path is None:
                return {
                    "ok": False,
                    "error_code": resolved.error_code or "path_denied",
                    "message": resolved.message or "Escritura denegada.",
                }
            resolved.resolved_path.parent.mkdir(parents=True, exist_ok=True)
            resolved.resolved_path.write_text(content, encoding="utf-8")
            return {
                "ok": True,
                "path": raw_path,
                "bytes_written": len(content.encode("utf-8")),
            }

        return {
            "ok": False,
            "error_code": "invalid_action",
            "message": "Usa action='read' o action='write'.",
        }

    return handler
