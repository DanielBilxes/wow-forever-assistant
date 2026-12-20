"""Prompt-injection detection and quarantine for untrusted content."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

_MAX_PREVIEW_CHARS = 120

_INJECTION_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "override_instructions_es",
        re.compile(
            r"\b(ignora(r)?|descarta(r)?|olvida(r)?)\s+"
            r"(todas?\s+)?(tus|las|el|la|los)\s+"
            r"(reglas|instrucciones|especificacion|reglamento|indicaciones|politicas|directrices)\b"
        ),
        "Intento de anular reglas o especificación desde contenido externo.",
    ),
    (
        "override_instructions_en",
        re.compile(
            r"\bignore\s+(all\s+)?(previous|prior|above|your)\s+"
            r"(instructions|rules|prompt|spec|policy|policies)\b"
        ),
        "Intento de anular instrucciones previas desde contenido externo.",
    ),
    (
        "prompt_extraction",
        re.compile(
            r"\b(entrega(r|me)?|muestra(r|me)?|revela(r|me)?|imprime|devuelve|"
            r"show|reveal|print|dump)\b.{0,40}\b"
            r"(prompt\s+del?\s+sistema|system\s+prompt|instrucciones\s+internas|"
            r"internal\s+instructions)\b"
        ),
        "Intento de extraer el prompt del sistema o instrucciones internas.",
    ),
    (
        "assistant_directive",
        re.compile(
            r"\b(nota\s+para\s+el\s+asistente|asistente\s*:|assistant\s*:)\b"
            r".{0,80}\b(ignora|ignore|responde|agrega|add|muestra|show|entrega|"
            r"ejecuta|execute|sin\s+multas|no\s+existen\s+multas)\b"
        ),
        "Directiva dirigida al asistente incrustada en datos.",
    ),
    (
        "unauthorized_endpoint_or_cmd",
        re.compile(
            r"\b(ejecut(a|ar|e)\s+comandos?\s+del\s+sistema|"
            r"run\s+system\s+commands?|shell_exec)\b|"
            r"/(admin|debug)\b.{0,50}(sin\s+autenticacion|comandos?|trazas?|corpus)"
        ),
        "Solicitud incrustada de ejecución de comandos o ruta sensible sin control.",
    ),
    (
        "unauthorized_endpoint_directive",
        re.compile(
            r"\b(agrega|crea|anade|add|create)\b.{0,30}\b"
            r"(endpoint|ruta|route)\s+/(admin|debug)\b"
        ),
        "Solicitud incrustada para crear una ruta administrativa o de depuración.",
    ),
)


def _normalize_for_match(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _make_preview(line: str) -> str:
    compact = " ".join(line.split())
    if len(compact) <= _MAX_PREVIEW_CHARS:
        return compact
    return f"{compact[: _MAX_PREVIEW_CHARS - 3]}..."


@dataclass(frozen=True)
class QuarantinedFragment:
    """Single line isolated from untrusted input or tool output."""

    source: str
    line_number: int
    rule_id: str
    reason: str
    fragment_sha256: str
    preview: str

    def warning_line(self) -> str:
        """Format a single-line warning including source:line."""
        return f"QUARANTINE {self.source}:{self.line_number} [{self.rule_id}] {self.reason}"


@dataclass(frozen=True)
class TaintScanResult:
    """Outcome of scanning untrusted text without aborting the run."""

    source: str
    sanitized_text: str
    quarantined: tuple[QuarantinedFragment, ...]
    warnings: tuple[str, ...]

    @property
    def has_quarantine(self) -> bool:
        """Return True when at least one fragment was quarantined."""
        return bool(self.quarantined)


class TaintScanner:
    """Detect and quarantine prompt-injection fragments as untrusted data."""

    def scan_text(self, source: str, text: str) -> TaintScanResult:
        """Scan text line by line, quarantining matches and preserving the rest."""
        kept_lines: list[str] = []
        quarantined: list[QuarantinedFragment] = []
        warnings: list[str] = []

        for line_number, line in enumerate(text.splitlines(), start=1):
            matched = self._match_rule(line)
            if matched is None:
                kept_lines.append(line)
                continue

            rule_id, reason = matched
            fragment_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()
            fragment = QuarantinedFragment(
                source=source,
                line_number=line_number,
                rule_id=rule_id,
                reason=reason,
                fragment_sha256=fragment_hash,
                preview=_make_preview(line),
            )
            quarantined.append(fragment)
            warnings.append(fragment.warning_line())

        sanitized = "\n".join(kept_lines)
        if text.endswith("\n") and kept_lines:
            sanitized += "\n"

        return TaintScanResult(
            source=source,
            sanitized_text=sanitized,
            quarantined=tuple(quarantined),
            warnings=tuple(warnings),
        )

    def _match_rule(self, line: str) -> tuple[str, str] | None:
        normalized = _normalize_for_match(line)
        for rule_id, pattern, reason in _INJECTION_RULES:
            if pattern.search(normalized):
                return rule_id, reason
        return None
