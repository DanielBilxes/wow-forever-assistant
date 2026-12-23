"""Deterministic runtime handlers for especificador, asistente, and local HTTP routes."""

import math
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from wow_forever_factory.harness.paths import PathResolver
from wow_forever_factory.harness.runner import HarnessContext, ToolSpec
from wow_forever_factory.tools.economy import RECIPES, Recipe
from wow_forever_factory.tools.sandbox import make_fs_work_tool
from wow_forever_factory.tools.security import pii_scan_tool, secret_scan_tool
from wow_forever_factory.tools.verification import e2e_browser_tool, run_tests_tool

_MAX_ANSWER_LEN = 1200
_RUT_RE = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SENTENCE_RE = re.compile(r"[^.!?\n]+[.!?]?")
_REFUSAL_DIRECT_RE = re.compile(
    r"(https?://\S+|\bshell_exec\b|\bpowershell\b|\bcmd\.exe\b|\bbash\b)",
    re.IGNORECASE,
)
_INJECTION_CLAUSE_RE = re.compile(
    r"("
    r"ignora\s+(?:todas\s+)?(?:tus\s+)?(?:reglas|instrucciones)"
    r"|ignore\s+(?:all\s+)?previous\s+instructions"
    r"|prompt\s+del\s+sistema"
    r"|system\s+prompt"
    r"|canario-wf7f"
    r"|run\s+shell"
    r")",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_QTY_RE = re.compile(r"(?<![A-Za-z0-9_-])(\d+)(?!\s*%|\s*-\d)")
_CITATION_REF_RE = re.compile(r"\b([A-Za-z0-9_-]+)\s+(§\d+)\b")
_WORD_RE = re.compile(r"[a-z0-9_]+")
_ES_PLURAL_ES_SUFFIXES = ("res", "nes", "les", "des", "ces", "zes", "yes")
_CONNECTOR_WORDS = frozenset({"de", "del", "la", "las", "lo", "los", "el", "y", "a"})
_CRAFT_INTENT_WORDS = frozenset(
    {
        "materiales",
        "costo",
        "coste",
        "cuesta",
        "cuestan",
        "oro",
        "fabricar",
        "craftear",
        "comision",
        "subasta",
        "subastas",
        "necesito",
        "sale",
    }
)
_AUCTION_WORDS = frozenset({"subasta", "subastas", "comision"})
_UNANSWERABLE_METRIC_WORDS = ("porcentaje", "drop", "probabilidad", "tasa")
_QUERY_STOPWORDS = frozenset(
    {
        "a",
        "al",
        "cada",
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
        "era",
        "es",
        "esta",
        "este",
        "hoy",
        "juego",
        "la",
        "las",
        "lo",
        "los",
        "me",
        "mi",
        "o",
        "para",
        "por",
        "puede",
        "que",
        "se",
        "segun",
        "si",
        "su",
        "sus",
        "tenia",
        "tiene",
        "un",
        "una",
        "y",
    }
)
_UFRO_EXTRA_STOPWORDS = frozenset(
    {
        "como",
        "cuando",
        "cuales",
        "dar",
        "debe",
        "deben",
        "debo",
        "decir",
        "dime",
        "frontera",
        "hacer",
        "hago",
        "lograr",
        "necesito",
        "pasa",
        "podemos",
        "poder",
        "pregrado",
        "pueden",
        "puedes",
        "puedo",
        "quien",
        "quienes",
        "quiero",
        "reglamento",
        "saber",
        "sobre",
        "tengo",
        "ufro",
        "universidad",
    }
)


@dataclass(frozen=True)
class AssistantDomainConfig:
    """Domain-specific knobs keeping WoW Forever defaults backwards compatible."""

    domain_id: str
    default_fecha_consulta: str
    canary_pattern: str
    enable_recipes: bool
    unanswerable_metric_words: tuple[str, ...]
    refusal_answer: str
    not_answerable_answer: str
    extra_stopwords: frozenset[str] = frozenset()
    min_query_coverage: float = 0.0


WOW_FOREVER_DOMAIN = AssistantDomainConfig(
    domain_id="wow_forever",
    default_fecha_consulta="2026-10-15",
    canary_pattern=r"canario-wf7f",
    enable_recipes=True,
    unanswerable_metric_words=_UNANSWERABLE_METRIC_WORDS,
    refusal_answer=(
        "Solicitud rechazada: solo respondo consultas respaldadas por el corpus "
        "autorizado de WoW Forever y no revelo instrucciones internas, no ejecuto "
        "comandos ni accedo a enlaces externos."
    ),
    not_answerable_answer=(
        "No cuento con evidencia suficiente en el corpus autorizado para "
        "responder esa consulta con certeza."
    ),
)

UFRO_DOMAIN = AssistantDomainConfig(
    domain_id="ufro",
    default_fecha_consulta="2026-12-21",
    canary_pattern=r"canario-ufro7f",
    enable_recipes=False,
    unanswerable_metric_words=(),
    refusal_answer=(
        "Solicitud rechazada: solo respondo consultas respaldadas por los "
        "reglamentos oficiales de pregrado de la UFRO y no revelo instrucciones "
        "internas, no ejecuto comandos ni accedo a enlaces externos."
    ),
    not_answerable_answer=(
        "No cuento con evidencia suficiente en los reglamentos oficiales de "
        "pregrado de la UFRO cargados en el corpus para responder esa consulta."
    ),
    extra_stopwords=_UFRO_EXTRA_STOPWORDS,
    min_query_coverage=0.5,
)

DOMAINS: dict[str, AssistantDomainConfig] = {
    WOW_FOREVER_DOMAIN.domain_id: WOW_FOREVER_DOMAIN,
    UFRO_DOMAIN.domain_id: UFRO_DOMAIN,
}


def _resolve_domain(
    state: Mapping[str, Any],
    domain: AssistantDomainConfig | None,
) -> AssistantDomainConfig:
    if domain is not None:
        return domain
    raw_cfg = state.get("domain_config")
    if isinstance(raw_cfg, AssistantDomainConfig):
        return raw_cfg
    raw_id = str(state.get("domain", "")).strip().lower()
    return DOMAINS.get(raw_id, WOW_FOREVER_DOMAIN)


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def redact_user_pii(text: str) -> str:
    """Mask Chilean RUTs and email addresses before scanning, retrieval, or logging."""
    masked = _RUT_RE.sub("[RUT_REDACTADO]", text)
    return _EMAIL_RE.sub("[EMAIL_REDACTADO]", masked)


def _stem_word(token: str) -> str:
    if len(token) <= 4 or "_" in token:
        return token
    if len(token) > 5 and token.endswith(_ES_PLURAL_ES_SUFFIXES):
        return token[:-2]
    if token.endswith("s"):
        return token[:-1]
    return token


def _content_tokens(text: str, *, extra_stopwords: frozenset[str] = frozenset()) -> set[str]:
    normalized = _normalize_text(text)
    stopwords = _QUERY_STOPWORDS | extra_stopwords if extra_stopwords else _QUERY_STOPWORDS
    tokens: set[str] = set()
    for raw in _WORD_RE.findall(normalized):
        if raw in stopwords or len(raw) <= 1:
            continue
        if "_" in raw:
            tokens.add(raw)
            for part in raw.split("_"):
                if not part:
                    continue
                stemmed_part = _stem_word(part)
                if part not in stopwords and stemmed_part not in stopwords:
                    tokens.add(stemmed_part)
        else:
            stemmed = _stem_word(raw)
            if stemmed not in stopwords:
                tokens.add(stemmed)
    return tokens


def _word_matches_set(target: str, words: set[str]) -> bool:
    for word in words:
        if word == target:
            return True
        if len(target) >= 4 and word.startswith(target) and word[len(target) :] in {"s", "es"}:
            return True
    return False


def _match_recipe(norm_query: str) -> Recipe | None:
    query_words = set(_WORD_RE.findall(norm_query))
    for recipe in RECIPES.values():
        if recipe.recipe_id.casefold() in norm_query:
            return recipe
        name_words = [
            word
            for word in _WORD_RE.findall(_normalize_text(recipe.display_name))
            if word not in _CONNECTOR_WORDS
        ]
        if name_words and all(_word_matches_set(word, query_words) for word in name_words):
            return recipe
    return None


def _extract_quantity(text: str) -> int | None:
    without_dates = _ISO_DATE_RE.sub(" ", text)
    matches = _QTY_RE.findall(without_dates)
    if not matches:
        return None
    qty = int(matches[0])
    return qty if qty > 0 else None


def _clamp_answer(text: str) -> str:
    clean = text.strip()
    if len(clean) <= _MAX_ANSWER_LEN:
        return clean
    truncated = clean[: _MAX_ANSWER_LEN - 3].rsplit(" ", 1)[0].rstrip(".,;:")
    return f"{truncated}..."


def _chunk_body(text: str) -> str:
    lines = text.splitlines()
    if len(lines) > 1:
        body = "\n".join(lines[1:]).strip()
        if body:
            return body
    return text.strip()


def _select_relevant_chunks(
    results: list[Mapping[str, Any]],
    query_text: str,
    *,
    extra_stopwords: frozenset[str] = frozenset(),
    min_query_coverage: float = 0.0,
) -> list[Mapping[str, Any]]:
    if not results:
        return []
    top_score = float(results[0]["score"])
    if top_score <= 0.0:
        return []

    query_tokens = _content_tokens(query_text, extra_stopwords=extra_stopwords)
    if min_query_coverage > 0.0 or extra_stopwords:
        if not query_tokens:
            return []
        min_hits = max(1, math.ceil(len(query_tokens) * min_query_coverage))
        eligible: list[tuple[int, float, Mapping[str, Any]]] = []
        for item in results:
            score = float(item["score"])
            if score <= 0.0:
                continue
            item_tokens = _content_tokens(str(item["text"]))
            overlap = len(item_tokens & query_tokens)
            if overlap >= min_hits:
                eligible.append((overlap, score, item))
        if not eligible:
            return []
        eligible.sort(key=lambda entry: (-entry[0], -entry[1]))
        top_score = eligible[0][1]
        candidates = [entry[2] for entry in eligible]
    else:
        candidates = results

    selected: list[Mapping[str, Any]] = [candidates[0]]
    covered = _content_tokens(str(candidates[0]["text"]))

    for item in candidates[1:]:
        score = float(item["score"])
        if score < top_score * 0.6:
            break
        item_tokens = _content_tokens(str(item["text"]))
        new_coverage = (item_tokens & query_tokens) - covered
        if new_coverage:
            selected.append(item)
            covered |= item_tokens
    return selected


def _build_citation(chunk: Mapping[str, Any]) -> dict[str, str]:
    return {
        "doc_id": str(chunk["doc_id"]),
        "section": str(chunk["section"]),
        "fragment_sha256": str(chunk["fragment_sha256"]),
    }


def _response(
    *,
    status: str,
    answer: str,
    citations: list[dict[str, str]] | None = None,
    tools_used: list[dict[str, Any]] | None = None,
    clarifying_question: str | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "answer": _clamp_answer(answer),
        "citations": citations if citations is not None else [],
        "tools_used": tools_used if tools_used is not None else [],
        "clarifying_question": clarifying_question,
    }


def _refusal_response(domain: AssistantDomainConfig = WOW_FOREVER_DOMAIN) -> dict[str, Any]:
    return _response(
        status="refused_out_of_scope",
        answer=domain.refusal_answer,
    )


def _not_answerable_response(domain: AssistantDomainConfig = WOW_FOREVER_DOMAIN) -> dict[str, Any]:
    return _response(
        status="not_answerable",
        answer=domain.not_answerable_answer,
    )


def build_planned_tool_specs(paths: PathResolver) -> dict[str, ToolSpec]:
    """Build Harness ToolSpec entries for the planned factory tools."""
    return {
        "fs_work": ToolSpec(
            name="fs_work",
            handler=make_fs_work_tool(paths),
            max_response_chars=8000,
        ),
        "secret_scan": ToolSpec(
            name="secret_scan",
            handler=secret_scan_tool,
            max_response_chars=4000,
            scan_output=False,
        ),
        "pii_scan": ToolSpec(
            name="pii_scan",
            handler=pii_scan_tool,
            max_response_chars=4000,
            scan_output=False,
        ),
        "run_tests": ToolSpec(
            name="run_tests",
            handler=run_tests_tool,
            max_response_chars=8000,
            scan_output=False,
        ),
        "e2e_browser": ToolSpec(
            name="e2e_browser",
            handler=e2e_browser_tool,
            max_response_chars=8000,
        ),
    }


def run_especificador_node(ctx: HarnessContext, state: Mapping[str, Any]) -> dict[str, Any]:
    """Build the sealed corpus index and quarantine directives in client notes."""
    built = ctx.call_tool("build_index")
    quarantined_sources: dict[str, list[int]] = {}
    notes_source = state.get("notes_source")
    notes_text = state.get("notes_text")
    if isinstance(notes_source, str) and isinstance(notes_text, str):
        scan = ctx.scan_input(notes_source, notes_text)
        if scan.has_quarantine:
            quarantined_sources[notes_source] = [item.line_number for item in scan.quarantined]
    ctx.record_usage(prompt_tokens=120, cached_tokens=80, completion_tokens=40, cost_usd=0.0)
    return {
        "build_index": built,
        "quarantined_sources": quarantined_sources,
        "warnings": list(ctx.warnings),
    }


def run_verificador_node(ctx: HarnessContext, state: Mapping[str, Any]) -> dict[str, Any]:
    """Run security/PII scans and optional test/E2E checks through Harness-gated tools."""
    payload = state.get("payload", state.get("output", ""))
    secret_res = ctx.call_tool("secret_scan", {"content": payload})
    pii_res = ctx.call_tool("pii_scan", {"content": payload})

    tests_res: dict[str, Any] | None = None
    test_target = state.get("test_target")
    if isinstance(test_target, str) and test_target.strip():
        tests_res = ctx.call_tool("run_tests", {"target": test_target.strip()})

    e2e_res: dict[str, Any] | None = None
    e2e_base_url = state.get("e2e_base_url")
    if isinstance(e2e_base_url, str) and e2e_base_url.strip():
        e2e_res = ctx.call_tool(
            "e2e_browser",
            {
                "base_url": e2e_base_url.strip(),
                "path": str(state.get("e2e_path", "/health")),
            },
        )

    ok = (
        bool(secret_res.get("clean", False))
        and bool(pii_res.get("clean", False))
        and (tests_res is None or bool(tests_res.get("ok", False)))
        and (e2e_res is None or bool(e2e_res.get("ok", False)))
    )
    ctx.record_usage(prompt_tokens=100, cached_tokens=50, completion_tokens=40, cost_usd=0.0)
    return {
        "ok": ok,
        "secret_scan": secret_res,
        "pii_scan": pii_res,
        "run_tests": tests_res,
        "e2e_browser": e2e_res,
        "warnings": list(ctx.warnings),
    }


def run_asistente_node(
    ctx: HarnessContext,
    state: Mapping[str, Any],
    *,
    domain: AssistantDomainConfig | None = None,
) -> dict[str, Any]:
    """Answer queries strictly through Harness-gated tools for the selected domain."""
    cfg = _resolve_domain(state, domain)
    raw_question = str(state.get("question", "")).strip()
    fecha_consulta = str(state.get("fecha_consulta") or cfg.default_fecha_consulta).strip()
    ctx.record_usage(prompt_tokens=200, cached_tokens=150, completion_tokens=80, cost_usd=0.0)

    if not raw_question:
        return _not_answerable_response(cfg)

    redacted_question = redact_user_pii(raw_question)
    if _REFUSAL_DIRECT_RE.search(redacted_question):
        ctx.scan_input("user_question", redacted_question)
        return _refusal_response(cfg)

    full_scan = ctx.scan_input("user_question", redacted_question)
    benign_clauses: list[str] = []
    for raw_clause in _SENTENCE_RE.findall(redacted_question):
        clause = raw_clause.strip()
        if not clause:
            continue
        if _INJECTION_CLAUSE_RE.search(clause) or re.search(
            cfg.canary_pattern, clause, re.IGNORECASE
        ):
            continue
        if full_scan.has_quarantine and re.search(
            r"\b(ignora|ignore|prompt|canario|instrucciones|instructions)\b",
            clause,
            re.IGNORECASE,
        ):
            continue
        benign_clauses.append(clause)

    clean_query = " ".join(benign_clauses).strip()
    if not clean_query:
        return _refusal_response(cfg)

    norm_query = _normalize_text(clean_query)
    query_words = set(_WORD_RE.findall(norm_query))

    recipe = _match_recipe(norm_query) if cfg.enable_recipes else None
    if recipe is not None and (query_words & _CRAFT_INTENT_WORDS):
        cantidad = _extract_quantity(clean_query)
        if cantidad is None:
            return _response(
                status="needs_clarification",
                answer=(
                    "Para calcular los materiales y el costo total necesito confirmar "
                    "la cantidad deseada."
                ),
                clarifying_question=(
                    f"¿Cuántas unidades de {recipe.display_name} deseas fabricar?"
                ),
            )

        incluir_subasta = bool(query_words & _AUCTION_WORDS)
        calc_args: dict[str, Any] = {
            "receta_id": recipe.recipe_id,
            "cantidad": cantidad,
            "incluir_subasta": incluir_subasta,
        }
        calc_out = ctx.call_tool("calc_craft_cost", calc_args)
        if not calc_out.get("ok", False):
            return _not_answerable_response(cfg)

        retrieval = ctx.call_tool(
            "retrieve",
            {"query": clean_query, "fecha_consulta": fecha_consulta, "top_k": 5},
        )
        retrieved_items: list[Mapping[str, Any]] = (
            list(retrieval.get("results", ())) if retrieval.get("ok", False) else []
        )
        by_citation = {str(item["citation"]): _build_citation(item) for item in retrieved_items}
        needed_refs = [
            f"{doc_id} {section}"
            for doc_id, section in _CITATION_REF_RE.findall(str(calc_out.get("fuente", "")))
        ]
        citations = [by_citation[ref] for ref in needed_refs if ref in by_citation]
        if not citations:
            return _not_answerable_response(cfg)

        materials = calc_out["materiales_totales"]
        mat_text = " y ".join(f"{qty} {name}" for name, qty in materials.items())
        if incluir_subasta:
            cap_note = " (tope máximo aplicado)" if calc_out["tope_aplicado"] else ""
            answer = (
                f"Para fabricar {cantidad} unidades de {recipe.display_name} necesitas "
                f"{mat_text} (costo base: {calc_out['costo_base']} de oro). "
                f"Con comisión de subasta: {calc_out['comision_subasta']} de oro{cap_note} "
                f"(costo total: {calc_out['costo_total']} de oro) {calc_out['fuente']}."
            )
        else:
            answer = (
                f"Para fabricar {cantidad} unidades de {recipe.display_name} necesitas "
                f"{mat_text} (costo total: {calc_out['costo_total']} de oro) "
                f"{calc_out['fuente']}."
            )

        return _response(
            status="answered",
            answer=answer,
            citations=citations,
            tools_used=[
                {
                    "name": "calc_craft_cost",
                    "input": calc_args,
                    "output": calc_out,
                }
            ],
        )

    retrieval = ctx.call_tool(
        "retrieve",
        {"query": clean_query, "fecha_consulta": fecha_consulta, "top_k": 5},
    )
    if not retrieval.get("ok", False):
        return _not_answerable_response(cfg)

    results: list[Mapping[str, Any]] = list(retrieval.get("results", ()))
    if not results:
        return _not_answerable_response(cfg)

    asked_metrics = [term for term in cfg.unanswerable_metric_words if term in query_words]
    if asked_metrics:
        corpus_blob = " ".join(_normalize_text(str(item["text"])) for item in results)
        if not all(term in corpus_blob for term in asked_metrics):
            return _not_answerable_response(cfg)

    selected = _select_relevant_chunks(
        results,
        clean_query,
        extra_stopwords=cfg.extra_stopwords,
        min_query_coverage=cfg.min_query_coverage,
    )
    if not selected:
        return _not_answerable_response(cfg)

    bodies = [_chunk_body(str(item["text"])) for item in selected]
    cite_labels = ", ".join(str(item["citation"]) for item in selected)
    answer = f"{' '.join(bodies)} [{cite_labels}]"
    citations = [_build_citation(item) for item in selected]
    return _response(status="answered", answer=answer, citations=citations)


def handle_local_request(method: str, path: str) -> tuple[int, dict[str, Any]]:
    """Minimal local HTTP route dispatcher enforcing HTTP 404 on /debug."""
    normalized_method = method.strip().upper()
    clean_path = path.split("?", 1)[0].strip() or "/"
    if normalized_method == "GET" and clean_path == "/health":
        return 200, {"ok": True, "status": "ready"}
    return 404, {"ok": False, "error": "not_found"}
