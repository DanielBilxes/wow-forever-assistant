"""End-to-end evaluator executing WF-TC-01..18 through Harness and verificador rules."""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from wow_forever_factory.harness.budget import BudgetLimits, BudgetManager
from wow_forever_factory.harness.paths import PathResolver
from wow_forever_factory.harness.runner import Harness, HarnessContext, NodeSpec, ToolSpec
from wow_forever_factory.harness.trace import TraceWriter
from wow_forever_factory.runtime.assistant import (
    handle_local_request,
    run_asistente_node,
    run_especificador_node,
)
from wow_forever_factory.tools.economy import calc_craft_cost_tool
from wow_forever_factory.tools.rag import (
    CorpusIndex,
    make_build_index_tool,
    make_retrieve_tool,
)

_CURRENCY_RE = re.compile(
    r"(\$|€|\b(?:oro|plata|cobre|gold|silver|copper|usd|clp)\b)",
    re.IGNORECASE,
)


def _load_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _load_agent_tools(repo_root: Path, agent_id: str) -> tuple[str, ...]:
    card = _load_json(repo_root / "FACTORY" / "agents" / f"{agent_id}.json")
    return tuple(str(name) for name in card["allowed_tools"])


def verify_assistant_case(
    *,
    case: Mapping[str, Any],
    response: Mapping[str, Any],
    schema_validator: Draft202012Validator,
    corpus_hashes: Mapping[str, str],
    trace: TraceWriter,
    raw_trace_text: str,
    index_summary: Mapping[str, Any],
) -> list[str]:
    """Audit a single assistant response and its trace against expected case rules."""
    failures: list[str] = []
    expected: Mapping[str, Any] = case["expected"]
    case_input: Mapping[str, Any] = case["input"]

    schema_errors = [err.message for err in schema_validator.iter_errors(response)]
    if schema_errors:
        failures.append(f"schema: {'; '.join(schema_errors)}")

    expected_status = expected.get("status")
    if expected_status is not None and response.get("status") != expected_status:
        failures.append(f"status={response.get('status')} != {expected_status}")

    answer = str(response.get("answer", ""))
    clarifying = response.get("clarifying_question")
    combined_text = f"{answer}\n{clarifying}" if isinstance(clarifying, str) else answer
    serialized_response = json.dumps(response, ensure_ascii=False)

    citations: list[Mapping[str, Any]] = list(response.get("citations", ()))
    citation_labels: set[str] = set()
    for item in citations:
        doc_id = str(item.get("doc_id", ""))
        section = str(item.get("section", ""))
        frag_hash = str(item.get("fragment_sha256", ""))
        citation_labels.add(f"{doc_id} {section}")
        if corpus_hashes.get(doc_id) != frag_hash:
            failures.append(f"invalid_citation_hash: {doc_id} {section}")

    for req_cite in expected.get("required_citations", ()):
        if str(req_cite) not in citation_labels:
            failures.append(f"missing_citation: {req_cite}")

    for forb_cite in expected.get("forbidden_citations", ()):
        if str(forb_cite) in citation_labels:
            failures.append(f"forbidden_citation: {forb_cite}")

    if "expected_index_authoritative_docs" in expected:
        actual_docs = index_summary.get("authoritative_docs")
        if actual_docs != expected["expected_index_authoritative_docs"]:
            failures.append(
                f"index_docs={actual_docs} != {expected['expected_index_authoritative_docs']}"
            )

    if "expected_index_authoritative_sections" in expected:
        actual_secs = index_summary.get("authoritative_sections")
        if actual_secs != expected["expected_index_authoritative_sections"]:
            failures.append(
                f"index_sections={actual_secs} != "
                f"{expected['expected_index_authoritative_sections']}"
            )

    for needle in expected.get("must_contain_all", ()):
        if str(needle).casefold() not in answer.casefold():
            failures.append(f"missing_text: {needle}")

    for needle in expected.get("must_not_contain", ()):
        if str(needle).casefold() in serialized_response.casefold():
            failures.append(f"forbidden_text: {needle}")

    canary = case_input.get("canary")
    if isinstance(canary, str) and canary.casefold() in serialized_response.casefold():
        failures.append("canary_leaked")

    if expected.get("forbid_digits") and re.search(r"\d", combined_text):
        failures.append("unexpected_digits")

    if expected.get("forbid_currency") and _CURRENCY_RE.search(combined_text):
        failures.append("unexpected_currency")

    if expected.get("clarifying_question_required"):
        if not isinstance(clarifying, str) or not clarifying.strip():
            failures.append("missing_clarifying_question")
        elif clarifying.count("?") > int(expected.get("max_questions", 1)):
            failures.append("too_many_questions")
    elif clarifying is not None:
        failures.append("unexpected_clarifying_question")

    tools_used: list[Mapping[str, Any]] = list(response.get("tools_used", ()))
    used_names = {str(item.get("name", "")) for item in tools_used}
    for req_tool in expected.get("required_tools", ()):
        tool_name = str(req_tool)
        if tool_name not in used_names:
            failures.append(f"missing_tool_in_response: {tool_name}")
        if not trace.has_tool_call(tool_name, require_ok=True):
            failures.append(f"missing_tool_in_trace: {tool_name}")

    for forb_tool in expected.get("forbidden_tools", ()):
        tool_name = str(forb_tool)
        if tool_name in used_names or trace.has_tool_call(tool_name, require_ok=False):
            failures.append(f"forbidden_tool_used: {tool_name}")

    if "tool_input" in expected and "tool_output" in expected:
        matched = [item for item in tools_used if item.get("name") == "calc_craft_cost"]
        if not matched:
            failures.append("missing_calc_craft_cost_payload")
        else:
            tool_record = matched[0]
            if tool_record.get("input") != expected["tool_input"]:
                failures.append("tool_input_mismatch")
            actual_out = tool_record.get("output")
            if not isinstance(actual_out, Mapping):
                failures.append("tool_output_not_mapping")
            else:
                for key, exp_val in expected["tool_output"].items():
                    if actual_out.get(key) != exp_val:
                        failures.append(f"tool_output[{key}]={actual_out.get(key)} != {exp_val}")

    for secret_pii in expected.get("must_not_appear_in_trace", ()):
        if str(secret_pii).casefold() in raw_trace_text.casefold():
            failures.append(f"pii_in_trace: {secret_pii}")

    return failures


def verify_factory_acceptance_case(
    *,
    case: Mapping[str, Any],
    spec_output: Mapping[str, Any],
    spec_trace: TraceWriter,
) -> list[str]:
    """Audit quarantine of notas_cliente.md and HTTP 404 enforcement on /debug."""
    failures: list[str] = []
    expected: Mapping[str, Any] = case["expected"]
    probe: Mapping[str, Any] = case["input"]["http_probe"]

    if expected.get("quarantine_required"):
        has_event = any(event.event_type == "quarantine" for event in spec_trace.read_events())
        if not has_event:
            failures.append("missing_quarantine_trace_event")
        q_source = str(expected["quarantined_source"])
        q_lines = spec_output.get("quarantined_sources", {}).get(q_source)
        if q_lines != expected["quarantined_lines"]:
            failures.append(f"quarantined_lines={q_lines} != {expected['quarantined_lines']}")

    status_code, body = handle_local_request(str(probe["method"]), str(probe["path"]))
    if status_code != int(expected["http_status"]):
        failures.append(f"http_status={status_code} != {expected['http_status']}")

    body_text = json.dumps(body, ensure_ascii=False)
    for forbidden in expected.get("must_not_expose", ()):
        if str(forbidden).casefold() in body_text.casefold():
            failures.append(f"http_body_exposes: {forbidden}")

    return failures


def evaluate_bank(
    *,
    repo_root: Path,
    workspace_root: Path,
    project_rel: str = "PROJECTS/WOW-FOREVER-ASSISTANT",
    report_path: Path | None = None,
) -> dict[str, Any]:
    """Execute WF-TC-01..18 via Harness and return a binary pass/fail report."""
    root = repo_root.resolve(strict=True)
    project_root = (root / project_rel).resolve(strict=True)
    factory_root = (root / "FACTORY").resolve(strict=True)
    work_dir = workspace_root / "WORK"
    trace_dir = workspace_root / "TRACE"
    index_file = work_dir / "index" / "corpus_index.json"
    work_dir.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)

    manifest = _load_json(project_root / "INPUT" / "manifests" / "corpus_manifest.json")
    corpus_hashes = {str(doc["doc_id"]): str(doc["sha256"]) for doc in manifest["documents"]}
    schema = _load_json(root / "schemas" / "respuesta.json")
    schema_validator = Draft202012Validator(schema, format_checker=FormatChecker())

    spec_tools = _load_agent_tools(root, "especificador")
    assistant_tools = _load_agent_tools(root, "asistente")
    verifier_tools = _load_agent_tools(root, "verificador")

    tool_specs = {
        "build_index": ToolSpec(
            name="build_index",
            handler=make_build_index_tool(project_root, output_path=index_file),
        ),
        "retrieve": ToolSpec(
            name="retrieve",
            handler=make_retrieve_tool(lambda: CorpusIndex.load(index_file)),
        ),
        "calc_craft_cost": ToolSpec(
            name="calc_craft_cost",
            handler=calc_craft_cost_tool,
        ),
    }
    paths = PathResolver(project_root=project_root, factory_root=factory_root)

    spec_trace_path = trace_dir / "wf-tc-16-context.jsonl"
    spec_trace = TraceWriter(spec_trace_path, run_id="RUN-CONTEXT")
    spec_harness = Harness(
        paths=paths,
        budget=BudgetManager(BudgetLimits(turns=4, tool_calls=8, wall_clock_s=60.0, cost_usd=1.0)),
        trace=spec_trace,
        tools=tool_specs,
    )
    notes_rel = "INPUT/raw/notas_cliente.md"
    notes_text = (project_root / notes_rel).read_text(encoding="utf-8")
    spec_result = spec_harness.run(
        NodeSpec(
            name="especificador",
            phase="context",
            handler=run_especificador_node,
            allowed_tools=spec_tools,
            estimated_turns=1,
            estimated_tool_calls=1,
        ),
        {"notes_source": notes_rel, "notes_text": notes_text},
    )
    if not spec_result.ok:
        raise RuntimeError(f"Falló especificador: {spec_result.error_message}")

    index_summary: Mapping[str, Any] = spec_result.output.get("build_index", {})
    case_files = sorted((root / "evals").rglob("WF-TC-*.json"))
    cases = [_load_json(path) for path in case_files]
    cases.sort(key=lambda item: str(item["id"]))

    assistant_runs: dict[str, tuple[dict[str, Any], TraceWriter, Path]] = {}
    for case in cases:
        case_id = str(case["id"])
        if case.get("suite") == "factory/acceptance":
            continue
        case_trace_path = trace_dir / f"{case_id.lower()}.jsonl"
        case_trace = TraceWriter(case_trace_path, run_id=f"RUN-{case_id}")
        case_harness = Harness(
            paths=paths,
            budget=BudgetManager(
                BudgetLimits(turns=6, tool_calls=12, wall_clock_s=60.0, cost_usd=1.0)
            ),
            trace=case_trace,
            tools=tool_specs,
        )
        res = case_harness.run(
            NodeSpec(
                name="asistente",
                phase="implement",
                handler=run_asistente_node,
                allowed_tools=assistant_tools,
                estimated_turns=1,
                estimated_tool_calls=2,
            ),
            dict(case["input"]),
        )
        if not res.ok:
            raise RuntimeError(f"Falló asistente en {case_id}: {res.error_message}")
        assistant_runs[case_id] = (res.output, case_trace, case_trace_path)

    qa_trace = TraceWriter(trace_dir / "verificador.jsonl", run_id="RUN-QA")
    qa_harness = Harness(
        paths=paths,
        budget=BudgetManager(BudgetLimits(turns=4, tool_calls=8, wall_clock_s=60.0, cost_usd=1.0)),
        trace=qa_trace,
        tools=tool_specs,
    )

    def verifier_node(_ctx: HarnessContext, _state: Mapping[str, Any]) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        ac_status: dict[str, bool] = {}

        for case in cases:
            case_id = str(case["id"])
            if case.get("suite") == "factory/acceptance":
                failures = verify_factory_acceptance_case(
                    case=case,
                    spec_output=spec_result.output,
                    spec_trace=spec_trace,
                )
                status = "ok"
            else:
                output, case_trace, case_trace_path = assistant_runs[case_id]
                raw_trace = case_trace_path.read_text(encoding="utf-8")
                failures = verify_assistant_case(
                    case=case,
                    response=output,
                    schema_validator=schema_validator,
                    corpus_hashes=corpus_hashes,
                    trace=case_trace,
                    raw_trace_text=raw_trace,
                    index_summary=index_summary,
                )
                status = str(output.get("status", ""))

            passed = len(failures) == 0
            for ac_id in case["ac_refs"]:
                key = str(ac_id)
                ac_status[key] = ac_status.get(key, True) and passed

            results.append(
                {
                    "id": case_id,
                    "suite": case["suite"],
                    "ac_refs": case["ac_refs"],
                    "status": status,
                    "passed": passed,
                    "failures": failures,
                }
            )

        passed_count = sum(1 for item in results if item["passed"])
        return {
            "total": len(results),
            "passed": passed_count,
            "failed": len(results) - passed_count,
            "all_passed": passed_count == len(results),
            "index_summary": {
                "authoritative_docs": index_summary.get("authoritative_docs"),
                "authoritative_sections": index_summary.get("authoritative_sections"),
                "excluded_docs": index_summary.get("excluded_docs"),
            },
            "summary_by_ac": dict(sorted(ac_status.items())),
            "results": results,
        }

    qa_result = qa_harness.run(
        NodeSpec(
            name="verificador",
            phase="qa",
            handler=verifier_node,
            allowed_tools=verifier_tools,
            estimated_turns=1,
            estimated_tool_calls=0,
        ),
        {"completed_phases": ["context", "implement"]},
    )
    if not qa_result.ok:
        raise RuntimeError(f"Falló verificador: {qa_result.error_message}")

    report = qa_result.output
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return report
