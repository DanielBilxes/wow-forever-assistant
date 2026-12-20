"""Path resolution and sandbox guardrails for the factory harness."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

AccessMode = Literal["read", "write"]


@dataclass(frozen=True)
class PathResult:
    """Structured outcome returned by PathResolver without raising."""

    ok: bool
    raw_path: str
    resolved_path: Path | None = None
    error_code: str | None = None
    message: str = ""
    suggestion: str | None = None


def _deny(
    raw_path: str,
    error_code: str,
    message: str,
    suggestion: str,
) -> PathResult:
    return PathResult(
        ok=False,
        raw_path=raw_path,
        error_code=error_code,
        message=message,
        suggestion=suggestion,
    )


def _split_scope(raw_path: str) -> tuple[str | None, str]:
    if raw_path.startswith("project:"):
        return "project", raw_path.removeprefix("project:")
    if raw_path.startswith("factory:"):
        return "factory", raw_path.removeprefix("factory:")
    return None, raw_path


class PathResolver:
    """Resolve project/factory paths and enforce sandbox write policies."""

    def __init__(
        self,
        project_root: Path,
        factory_root: Path | None = None,
        *,
        is_project_run: bool = True,
    ) -> None:
        self._project_root = project_root.resolve(strict=False)
        self._factory_root = (
            factory_root.resolve(strict=False) if factory_root is not None else None
        )
        self._is_project_run = is_project_run

    def resolve(self, raw_path: str, mode: AccessMode = "read") -> PathResult:
        """Resolve a path and report violations as structured data."""
        normalized = raw_path.strip()
        if not normalized or "\x00" in normalized:
            return _deny(
                raw_path,
                "invalid_path",
                "La ruta solicitada está vacía o contiene caracteres no válidos.",
                "Usa una ruta relativa como 'project:WORK/src/app.py'.",
            )

        scope, target = _split_scope(normalized)
        target_clean = target.replace("\\", "/").strip()
        if not target_clean:
            return _deny(
                raw_path,
                "invalid_path",
                "La ruta no incluye un destino después del prefijo.",
                "Indica un archivo relativo dentro de 'project:' o 'factory:'.",
            )

        candidate = Path(target_clean)
        if scope is not None:
            if candidate.is_absolute() or bool(candidate.drive) or target_clean.startswith("/"):
                return _deny(
                    raw_path,
                    "escape_attempt",
                    "No se permiten rutas absolutas con prefijo lógico.",
                    "Usa una ruta relativa dentro de la raíz permitida.",
                )
            base = self._project_root if scope == "project" else self._factory_root
            if base is None:
                return _deny(
                    raw_path,
                    "escape_attempt",
                    "No hay raíz FACTORY configurada para este prefijo.",
                    "Usa rutas dentro del proyecto bajo 'project:'.",
                )
            resolved = (base / target_clean).resolve(strict=False)
        elif candidate.is_absolute() or bool(candidate.drive):
            resolved = candidate.resolve(strict=False)
        else:
            resolved = (self._project_root / target_clean).resolve(strict=False)

        in_factory = self._factory_root is not None and resolved.is_relative_to(self._factory_root)
        in_project = resolved.is_relative_to(self._project_root)

        if scope == "factory":
            if not in_factory:
                return _deny(
                    raw_path,
                    "escape_attempt",
                    "La ruta intenta salir del directorio FACTORY.",
                    "Mantén las referencias dentro de 'factory:'.",
                )
            if mode == "write" and self._is_project_run:
                return _deny(
                    raw_path,
                    "factory_is_readonly_during_project_run",
                    "FACTORY es de solo lectura durante una corrida de proyecto.",
                    "Registra la mejora en 'project:MEMORY/proposals/'.",
                )
            return PathResult(ok=True, raw_path=raw_path, resolved_path=resolved)

        if not in_project:
            if mode == "write" and self._is_project_run and in_factory:
                return _deny(
                    raw_path,
                    "factory_is_readonly_during_project_run",
                    "FACTORY es de solo lectura durante una corrida de proyecto.",
                    "Registra la mejora en 'project:MEMORY/proposals/'.",
                )
            return _deny(
                raw_path,
                "escape_attempt",
                "La ruta intenta salir del sandbox del proyecto.",
                "Usa rutas relativas dentro de WORK/, OUTPUT/, SPEC/ o MEMORY/.",
            )

        if mode == "write":
            violation = self._check_project_write(raw_path, resolved)
            if violation is not None:
                return violation

        return PathResult(ok=True, raw_path=raw_path, resolved_path=resolved)

    def _check_project_write(self, raw_path: str, resolved: Path) -> PathResult | None:
        rel_parts = tuple(part.lower() for part in resolved.relative_to(self._project_root).parts)
        if not rel_parts:
            return _deny(
                raw_path,
                "invalid_path",
                "No se permite escribir sobre la raíz del proyecto.",
                "Especifica un archivo dentro de WORK/, OUTPUT/ o SPEC/.",
            )

        top = rel_parts[0]
        if top == "input":
            return _deny(
                raw_path,
                "input_is_sealed",
                "INPUT/ está sellado y no admite escrituras.",
                "Escribe artefactos derivados en WORK/, CONTEXT/ o OUTPUT/.",
            )

        if top == "memory":
            is_proposal = len(rel_parts) >= 3 and rel_parts[1] == "proposals"
            if not is_proposal:
                return _deny(
                    raw_path,
                    "memory_write_denied",
                    "Solo se permite escribir propuestas en MEMORY/proposals/.",
                    "Guarda una Memory Proposal en 'project:MEMORY/proposals/'.",
                )

        if top == "factory" and self._is_project_run:
            return _deny(
                raw_path,
                "factory_is_readonly_during_project_run",
                "FACTORY es de solo lectura durante una corrida de proyecto.",
                "Registra la mejora en 'project:MEMORY/proposals/'.",
            )

        return None
