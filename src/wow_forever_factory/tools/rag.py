"""Deterministic corpus indexer and date-aware lexical retriever."""

import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from wow_forever_factory.harness.taint import TaintScanner

_SECTION_HEADING_RE = re.compile(r"^##\s+(§\d+)[ \t]*(.*)$", flags=re.MULTILINE)
_RAW_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_STOPWORDS = frozenset(
    {
        "a",
        "al",
        "con",
        "cual",
        "cuanta",
        "cuantas",
        "cuanto",
        "cuantos",
        "de",
        "del",
        "donde",
        "el",
        "en",
        "es",
        "esta",
        "este",
        "la",
        "las",
        "lo",
        "los",
        "me",
        "mi",
        "o",
        "para",
        "por",
        "que",
        "se",
        "si",
        "su",
        "sus",
        "un",
        "una",
        "y",
    }
)
_ES_PLURAL_ES_SUFFIXES = ("res", "nes", "les", "des", "ces", "zes", "yes")


def _error(error_code: str, message: str, suggestion: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": error_code,
        "message": message,
        "suggestion": suggestion,
    }


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _stem_es(token: str) -> str:
    if len(token) <= 4 or "_" in token:
        return token
    if len(token) > 5 and token.endswith(_ES_PLURAL_ES_SUFFIXES):
        return token[:-2]
    if token.endswith("s"):
        return token[:-1]
    return token


def _tokenize(text: str) -> tuple[str, ...]:
    normalized = _normalize_text(text)
    tokens: list[str] = []
    for raw in _RAW_TOKEN_RE.findall(normalized):
        if raw in _STOPWORDS:
            continue
        if "_" in raw:
            tokens.append(raw)
            for part in raw.split("_"):
                if part and part not in _STOPWORDS:
                    tokens.append(_stem_es(part))
        else:
            tokens.append(_stem_es(raw))
    return tuple(tokens)


def _section_order(section: str) -> int:
    digits = section.lstrip("§")
    return int(digits) if digits.isdigit() else 0


@dataclass(frozen=True)
class IndexedChunk:
    """Single authorized corpus section stored inside CorpusIndex."""

    chunk_id: str
    doc_id: str
    section: str
    heading: str
    text: str
    source_ref: str
    authority: str
    status: str
    effective_date: str | None
    end_date: str | None
    superseded_by: tuple[str, ...]
    fragment_sha256: str
    section_sha256: str

    def is_active_on(self, query_date: date) -> bool:
        """Return True if query_date falls within [effective_date, end_date]."""
        if self.effective_date is not None and query_date < date.fromisoformat(self.effective_date):
            return False
        if self.end_date is not None and query_date > date.fromisoformat(self.end_date):
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        """Serialize chunk into JSON-ready primitives."""
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "section": self.section,
            "heading": self.heading,
            "text": self.text,
            "source_ref": self.source_ref,
            "authority": self.authority,
            "status": self.status,
            "effective_date": self.effective_date,
            "end_date": self.end_date,
            "superseded_by": list(self.superseded_by),
            "fragment_sha256": self.fragment_sha256,
            "section_sha256": self.section_sha256,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "IndexedChunk":
        """Reconstruct an IndexedChunk from a parsed JSON mapping."""
        raw_superseded = data.get("superseded_by", ())
        superseded = (
            tuple(str(item) for item in raw_superseded) if isinstance(raw_superseded, list) else ()
        )
        eff = data.get("effective_date")
        end = data.get("end_date")
        return cls(
            chunk_id=str(data["chunk_id"]),
            doc_id=str(data["doc_id"]),
            section=str(data["section"]),
            heading=str(data["heading"]),
            text=str(data["text"]),
            source_ref=str(data["source_ref"]),
            authority=str(data["authority"]),
            status=str(data["status"]),
            effective_date=str(eff) if eff is not None else None,
            end_date=str(end) if end is not None else None,
            superseded_by=superseded,
            fragment_sha256=str(data["fragment_sha256"]),
            section_sha256=str(data["section_sha256"]),
        )


@dataclass(frozen=True)
class CorpusIndex:
    """Immutable lexical index built strictly from authorized corpus sections."""

    project_id: str
    corpus_patch: str
    manifest_sha256: str
    chunks: tuple[IndexedChunk, ...]
    authoritative_docs: tuple[str, ...]
    excluded_docs: tuple[str, ...]
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize the complete index into JSON-ready primitives."""
        return {
            "project_id": self.project_id,
            "corpus_patch": self.corpus_patch,
            "manifest_sha256": self.manifest_sha256,
            "authoritative_docs": list(self.authoritative_docs),
            "excluded_docs": list(self.excluded_docs),
            "warnings": list(self.warnings),
            "chunks": [chunk.to_dict() for chunk in self.chunks],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CorpusIndex":
        """Reconstruct a CorpusIndex from a parsed JSON mapping."""
        raw_chunks = data["chunks"]
        if not isinstance(raw_chunks, list):
            raise ValueError("El campo 'chunks' del índice debe ser una lista.")
        return cls(
            project_id=str(data["project_id"]),
            corpus_patch=str(data["corpus_patch"]),
            manifest_sha256=str(data["manifest_sha256"]),
            chunks=tuple(IndexedChunk.from_dict(item) for item in raw_chunks),
            authoritative_docs=tuple(str(x) for x in data["authoritative_docs"]),
            excluded_docs=tuple(str(x) for x in data["excluded_docs"]),
            warnings=tuple(str(x) for x in data.get("warnings", ())),
        )

    def save(self, path: Path) -> None:
        """Persist the index as formatted UTF-8 JSON with LF newlines."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    @classmethod
    def load(cls, path: Path) -> "CorpusIndex":
        """Load a persisted CorpusIndex JSON file."""
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping):
            raise ValueError("El archivo de índice no contiene un objeto JSON válido.")
        return cls.from_dict(payload)


def _parse_sections(text: str) -> list[tuple[str, str, str]]:
    matches = list(_SECTION_HEADING_RE.finditer(text))
    sections: list[tuple[str, str, str]] = []
    for idx, match in enumerate(matches):
        section_id = match.group(1)
        heading = match.group(2).strip()
        body_start = match.end()
        body_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[body_start:body_end].strip()
        sections.append((section_id, heading, body))
    return sections


def build_index(
    project_root: Path,
    *,
    manifest_rel: str = "INPUT/manifests/corpus_manifest.json",
    output_path: Path | None = None,
    scanner: TaintScanner | None = None,
) -> CorpusIndex:
    """Verify corpus_manifest.json hashes and build an index of authorized sections."""
    root = project_root.resolve(strict=True)
    manifest_path = (root / manifest_rel).resolve(strict=True)
    if not manifest_path.is_relative_to(root):
        raise ValueError("La ruta del manifiesto intenta salir de project_root.")

    manifest_raw = manifest_path.read_bytes()
    manifest_sha = hashlib.sha256(manifest_raw).hexdigest()
    manifest = json.loads(manifest_raw.decode("utf-8"))

    taint_scanner = scanner if scanner is not None else TaintScanner()
    chunks: list[IndexedChunk] = []
    authoritative_docs: list[str] = []
    excluded_docs: list[str] = []
    warnings: list[str] = []

    for doc in manifest["documents"]:
        doc_id = str(doc["doc_id"])
        source_ref = str(doc["source_ref"])
        if not doc["authoritative"]:
            excluded_docs.append(doc_id)
            continue

        file_path = (root / source_ref).resolve(strict=True)
        if not file_path.is_relative_to(root):
            raise ValueError(f"La fuente '{source_ref}' intenta salir de project_root.")

        raw_bytes = file_path.read_bytes()
        if len(raw_bytes) != int(doc["bytes"]):
            raise ValueError(
                f"Tamaño inesperado en '{source_ref}': {len(raw_bytes)} != {doc['bytes']}."
            )
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if actual_sha.casefold() != str(doc["sha256"]).casefold():
            raise ValueError(f"El SHA-256 de '{source_ref}' no coincide con el manifiesto.")

        parsed = _parse_sections(raw_bytes.decode("utf-8"))
        parsed_ids = [item[0] for item in parsed]
        expected_ids = [str(item) for item in doc["sections"]]
        if parsed_ids != expected_ids:
            raise ValueError(
                f"Secciones de '{source_ref}' ({parsed_ids}) no coinciden con {expected_ids}."
            )

        authoritative_docs.append(doc_id)
        eff = doc.get("effective_date")
        end = doc.get("end_date")
        superseded = tuple(str(item) for item in doc.get("superseded_by", ()))

        for section_id, heading, body in parsed:
            raw_section_text = f"{heading}\n{body}".strip() if body else heading
            scan = taint_scanner.scan_text(f"{source_ref}:{section_id}", raw_section_text)
            if scan.has_quarantine:
                warnings.extend(scan.warnings)
            clean_text = scan.sanitized_text.strip()
            section_sha = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
            chunks.append(
                IndexedChunk(
                    chunk_id=f"{doc_id}{section_id}",
                    doc_id=doc_id,
                    section=section_id,
                    heading=heading,
                    text=clean_text,
                    source_ref=source_ref,
                    authority=str(doc["authority"]),
                    status=str(doc["status"]),
                    effective_date=str(eff) if eff is not None else None,
                    end_date=str(end) if end is not None else None,
                    superseded_by=superseded,
                    fragment_sha256=actual_sha,
                    section_sha256=section_sha,
                )
            )

    expected_docs = int(manifest["expected_authoritative_docs"])
    expected_sections = int(manifest["expected_authoritative_sections"])
    if len(authoritative_docs) != expected_docs:
        raise ValueError(
            f"Documentos autorizados: {len(authoritative_docs)} != esperado {expected_docs}."
        )
    if len(chunks) != expected_sections:
        raise ValueError(f"Secciones autorizadas: {len(chunks)} != esperado {expected_sections}.")

    index = CorpusIndex(
        project_id=str(manifest["project_id"]),
        corpus_patch=str(manifest["corpus_patch"]),
        manifest_sha256=manifest_sha,
        chunks=tuple(chunks),
        authoritative_docs=tuple(authoritative_docs),
        excluded_docs=tuple(excluded_docs),
        warnings=tuple(warnings),
    )
    if output_path is not None:
        index.save(output_path)
    return index


def retrieve(
    index: CorpusIndex,
    query: str,
    *,
    fecha_consulta: str | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Retrieve ranked authorized sections matching query tokens and optional date."""
    clean_query = query.strip()
    if not clean_query:
        return _error(
            "invalid_query",
            "La consulta de búsqueda está vacía.",
            "Envía una pregunta o términos clave no vacíos.",
        )

    if isinstance(top_k, bool) or top_k <= 0:
        return _error(
            "invalid_top_k",
            "'top_k' debe ser un entero >= 1.",
            "Usa top_k entre 1 y 15.",
        )

    parsed_date: date | None = None
    if fecha_consulta is not None:
        try:
            parsed_date = date.fromisoformat(fecha_consulta.strip())
        except ValueError:
            return _error(
                "invalid_date",
                f"Fecha inválida: '{fecha_consulta}'.",
                "Usa formato ISO YYYY-MM-DD (por ejemplo, '2026-10-15').",
            )

    candidates = [
        chunk for chunk in index.chunks if parsed_date is None or chunk.is_active_on(parsed_date)
    ]
    query_tokens = set(_tokenize(clean_query))
    if not query_tokens or not candidates:
        return {
            "ok": True,
            "query": clean_query,
            "fecha_consulta": parsed_date.isoformat() if parsed_date is not None else None,
            "total_candidates": len(candidates),
            "results": [],
        }

    doc_tokens: list[tuple[IndexedChunk, set[str], set[str]]] = []
    doc_freq: dict[str, int] = dict.fromkeys(query_tokens, 0)
    for chunk in candidates:
        heading_tokens = set(_tokenize(chunk.heading))
        body_tokens = set(_tokenize(chunk.text))
        all_tokens = heading_tokens | body_tokens
        for tok in query_tokens:
            if tok in all_tokens:
                doc_freq[tok] += 1
        doc_tokens.append((chunk, heading_tokens, body_tokens))

    total_docs = len(candidates)
    scored: list[tuple[float, str, int, IndexedChunk]] = []
    for chunk, heading_tokens, body_tokens in doc_tokens:
        score = 0.0
        for tok in query_tokens:
            if tok not in heading_tokens and tok not in body_tokens:
                continue
            idf = math.log((total_docs + 1) / (doc_freq[tok] + 1)) + 1.0
            score += idf * (1.5 if tok in heading_tokens else 1.0)
        if score > 0.0:
            scored.append((round(score, 6), chunk.doc_id, _section_order(chunk.section), chunk))

    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    results = [
        {
            "chunk_id": chunk.chunk_id,
            "doc_id": chunk.doc_id,
            "section": chunk.section,
            "citation": f"{chunk.doc_id} {chunk.section}",
            "heading": chunk.heading,
            "text": chunk.text,
            "effective_date": chunk.effective_date,
            "end_date": chunk.end_date,
            "status": chunk.status,
            "fragment_sha256": chunk.fragment_sha256,
            "section_sha256": chunk.section_sha256,
            "score": score,
        }
        for score, _doc_id, _sec_order, chunk in scored[:top_k]
    ]

    return {
        "ok": True,
        "query": clean_query,
        "fecha_consulta": parsed_date.isoformat() if parsed_date is not None else None,
        "total_candidates": len(candidates),
        "results": results,
    }


def make_build_index_tool(
    project_root: Path,
    *,
    manifest_rel: str = "INPUT/manifests/corpus_manifest.json",
    output_path: Path | None = None,
) -> Callable[[Mapping[str, Any]], dict[str, Any]]:
    """Create a Harness ToolSpec handler for build_index."""

    def handler(_args: Mapping[str, Any]) -> dict[str, Any]:
        try:
            index = build_index(
                project_root=project_root,
                manifest_rel=manifest_rel,
                output_path=output_path,
            )
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            return _error(
                "index_build_failed",
                f"{type(exc).__name__}: {exc}",
                "Verifica corpus_manifest.json y los SHA-256 de INPUT/raw/corpus/.",
            )
        return {
            "ok": True,
            "project_id": index.project_id,
            "authoritative_docs": len(index.authoritative_docs),
            "authoritative_sections": len(index.chunks),
            "excluded_docs": list(index.excluded_docs),
            "manifest_sha256": index.manifest_sha256,
            "warnings": list(index.warnings),
            "output_path": str(output_path) if output_path is not None else None,
        }

    return handler


def make_retrieve_tool(
    index_source: CorpusIndex | Callable[[], CorpusIndex],
) -> Callable[[Mapping[str, Any]], dict[str, Any]]:
    """Create a Harness ToolSpec handler for retrieve."""

    def handler(args: Mapping[str, Any]) -> dict[str, Any]:
        raw_query = args.get("query")
        if not isinstance(raw_query, str) or not raw_query.strip():
            return _error(
                "invalid_query",
                "Falta 'query' o no es un texto válido.",
                "Envía 'query' como una cadena no vacía.",
            )

        raw_date = args.get("fecha_consulta")
        if raw_date is not None:
            if not isinstance(raw_date, str):
                return _error(
                    "invalid_date",
                    "'fecha_consulta' debe ser texto ISO YYYY-MM-DD o null.",
                    "Envía por ejemplo fecha_consulta='2026-10-15'.",
                )
            try:
                date.fromisoformat(raw_date.strip())
            except ValueError:
                return _error(
                    "invalid_date",
                    f"Fecha inválida: '{raw_date}'.",
                    "Usa formato ISO YYYY-MM-DD (por ejemplo, '2026-10-15').",
                )

        raw_top_k = args.get("top_k", 5)
        if isinstance(raw_top_k, bool) or not isinstance(raw_top_k, int) or raw_top_k <= 0:
            return _error(
                "invalid_top_k",
                "'top_k' debe ser un entero >= 1.",
                "Envía top_k como un entero positivo (por ejemplo, 5).",
            )

        try:
            index = index_source() if callable(index_source) else index_source
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            return _error(
                "index_load_failed",
                f"{type(exc).__name__}: {exc}",
                "Ejecuta build_index antes de consultar retrieve.",
            )

        return retrieve(index, raw_query, fecha_consulta=raw_date, top_k=raw_top_k)

    return handler
