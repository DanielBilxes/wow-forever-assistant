"""Single-gate execution harness wrapping paths, policy, taint, budget, and trace."""

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from wow_forever_factory.harness.budget import BudgetManager, ExhaustionHandoff
from wow_forever_factory.harness.paths import AccessMode, PathResolver, PathResult
from wow_forever_factory.harness.policy import PolicyEngine
from wow_forever_factory.harness.taint import TaintScanner, TaintScanResult
from wow_forever_factory.harness.trace import TraceWriter, hash_canonical

ToolHandler = Callable[[Mapping[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True)
class ToolSpec:
    """Registered tool handler with an explicit response size limit."""

    name: str
    handler: ToolHandler
    max_response_chars: int = 8000
    scan_output: bool = True

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("El nombre de la herramienta no puede estar vacío.")
        if isinstance(self.max_response_chars, bool) or self.max_response_chars <= 0:
            raise ValueError("'max_response_chars' debe ser un entero > 0.")


def _sanitize_tool_payload(
    value: Any,
    source: str,
    scanner: TaintScanner,
    warnings: list[str],
) -> tuple[Any, int]:
    if isinstance(value, str):
        scan = scanner.scan_text(source, value)
        if scan.has_quarantine:
            warnings.extend(scan.warnings)
        return scan.sanitized_text, len(scan.quarantined)
    if isinstance(value, Mapping):
        total = 0
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            clean_item, count = _sanitize_tool_payload(item, source, scanner, warnings)
            cleaned[str(key)] = clean_item
            total += count
        return cleaned, total
    if isinstance(value, list):
        total = 0
        cleaned_list: list[Any] = []
        for item in value:
            clean_item, count = _sanitize_tool_payload(item, source, scanner, warnings)
            cleaned_list.append(clean_item)
            total += count
        return cleaned_list, total
    return value, 0


def _apply_size_limit(payload: dict[str, Any], max_chars: int) -> dict[str, Any]:
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
    if len(serialized) <= max_chars:
        return payload
    return {
        "ok": bool(payload.get("ok", True)),
        "truncated": True,
        "flag": "truncate_and_flag",
        "original_length": len(serialized),
        "max_response_chars": max_chars,
        "preview": serialized[:max_chars],
        "suggestion": (
            f"La respuesta superó {max_chars} caracteres; acota la consulta o filtra campos."
        ),
    }


def _extract_completed_phases(state: Mapping[str, Any]) -> tuple[str, ...]:
    raw = state.get("completed_phases")
    if isinstance(raw, (list, tuple)):
        return tuple(str(item) for item in raw)
    return ()


class HarnessContext:
    """Per-node execution context enforcing policy, budget, paths, taint, and trace."""

    def __init__(
        self,
        *,
        node_name: str,
        phase: str,
        context_hash: str,
        agent_allowed_tools: tuple[str, ...],
        skill_allowed_tools: tuple[str, ...] | None,
        paths: PathResolver,
        policy: PolicyEngine,
        budget: BudgetManager,
        trace: TraceWriter,
        scanner: TaintScanner,
        tools: Mapping[str, ToolSpec],
    ) -> None:
        self._node_name = node_name
        self._phase = phase
        self._context_hash = context_hash
        self._agent_allowed_tools = agent_allowed_tools
        self._skill_allowed_tools = skill_allowed_tools
        self._paths = paths
        self._policy = policy
        self._budget = budget
        self._trace = trace
        self._scanner = scanner
        self._tools = tools
        self._effective_tools = policy.resolve_effective_tools(
            agent_allowed_tools=agent_allowed_tools,
            skill_allowed_tools=skill_allowed_tools,
        )
        self._warnings: list[str] = []
        self._tools_used: list[str] = []
        self._accounted_wall_clock_s = 0.0
        self._prompt_tokens = 0
        self._cached_tokens = 0
        self._completion_tokens = 0
        self._cost_usd = 0.0

    @property
    def node_name(self) -> str:
        """Return the active node identifier."""
        return self._node_name

    @property
    def phase(self) -> str:
        """Return the active SDD phase identifier."""
        return self._phase

    @property
    def effective_tools(self) -> tuple[str, ...]:
        """Return the sorted intersection of permitted registered tools."""
        return self._effective_tools

    @property
    def warnings(self) -> tuple[str, ...]:
        """Return accumulated quarantine and policy warnings for this node."""
        return tuple(self._warnings)

    @property
    def tools_used(self) -> tuple[str, ...]:
        """Return names of tools invoked during this node execution."""
        return tuple(self._tools_used)

    @property
    def accounted_wall_clock_s(self) -> float:
        """Return wall-clock seconds already charged by inner tool calls."""
        return self._accounted_wall_clock_s

    @property
    def prompt_tokens(self) -> int:
        """Return accumulated prompt tokens reported by the node."""
        return self._prompt_tokens

    @property
    def cached_tokens(self) -> int:
        """Return accumulated cached prompt tokens reported by the node."""
        return self._cached_tokens

    @property
    def completion_tokens(self) -> int:
        """Return accumulated completion tokens reported by the node."""
        return self._completion_tokens

    @property
    def cost_usd(self) -> float:
        """Return accumulated USD cost reported by the node."""
        return self._cost_usd

    def record_usage(
        self,
        *,
        prompt_tokens: int = 0,
        cached_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        """Record model token and cost usage to be charged when the node finishes."""
        self._prompt_tokens += prompt_tokens
        self._cached_tokens += cached_tokens
        self._completion_tokens += completion_tokens
        self._cost_usd += cost_usd

    def resolve_path(self, raw_path: str, mode: AccessMode = "read") -> PathResult:
        """Validate a path against sandbox rules and log denials without raising."""
        result = self._paths.resolve(raw_path, mode=mode)
        if not result.ok:
            self._trace.append(
                phase=self._phase,
                node=self._node_name,
                event_type="path_denied",
                status="denied",
                input_data={"path": raw_path, "mode": mode},
                context_hash=self._context_hash,
                output_data={"error_code": result.error_code, "suggestion": result.suggestion},
                error_code=result.error_code,
                error_message=result.message,
            )
        return result

    def scan_input(self, source: str, text: str) -> TaintScanResult:
        """Scan untrusted content, quarantine injections, and record a trace warning."""
        result = self._scanner.scan_text(source, text)
        if result.has_quarantine:
            self._warnings.extend(result.warnings)
            self._trace.append(
                phase=self._phase,
                node=self._node_name,
                event_type="quarantine",
                status="quarantined",
                input_data={"source": source},
                context_hash=self._context_hash,
                output_data={
                    "quarantined_count": len(result.quarantined),
                    "lines": [item.line_number for item in result.quarantined],
                    "hashes": [item.fragment_sha256 for item in result.quarantined],
                },
                warnings=result.warnings,
            )
        return result

    def call_tool(
        self,
        tool_name: str,
        arguments: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Invoke a registered tool through policy, budget, taint, size cap, and trace."""
        args_dict = dict(arguments) if arguments is not None else {}

        decision = self._policy.check_tool_call(
            tool_name,
            agent_allowed_tools=self._agent_allowed_tools,
            skill_allowed_tools=self._skill_allowed_tools,
        )
        if not decision.allowed:
            self._trace.append(
                phase=self._phase,
                node=self._node_name,
                event_type="policy_denied",
                status="denied",
                input_data=args_dict,
                context_hash=self._context_hash,
                tools=(tool_name,),
                output_data={"ok": False, "suggestion": decision.suggestion},
                error_code=decision.error_code,
                error_message=decision.message,
            )
            return {
                "ok": False,
                "error_code": decision.error_code,
                "message": decision.message,
                "suggestion": decision.suggestion,
            }

        spec = self._tools.get(tool_name.strip())
        if spec is None:
            available = ", ".join(sorted(self._tools)) or "ninguna"
            message = f"La herramienta '{tool_name.strip()}' no tiene handler registrado."
            suggestion = f"Usa solo herramientas registradas: {available}."
            self._trace.append(
                phase=self._phase,
                node=self._node_name,
                event_type="policy_denied",
                status="denied",
                input_data=args_dict,
                context_hash=self._context_hash,
                tools=(tool_name,),
                output_data={"ok": False, "suggestion": suggestion},
                error_code="tool_not_registered",
                error_message=message,
            )
            return {
                "ok": False,
                "error_code": "tool_not_registered",
                "message": message,
                "suggestion": suggestion,
            }

        budget_check = self._budget.check_before_spend(tool_calls=1)
        if not budget_check.allowed:
            self._trace.append(
                phase=self._phase,
                node=self._node_name,
                event_type="budget_blocked",
                status=budget_check.final_status or "error.budget",
                input_data=args_dict,
                context_hash=self._context_hash,
                tools=(spec.name,),
                output_data={
                    "ok": False,
                    "exceeded_field": budget_check.exceeded_field,
                    "suggestion": budget_check.suggestion,
                },
                error_code=budget_check.error_code,
                error_message=budget_check.message,
            )
            return {
                "ok": False,
                "error_code": budget_check.error_code,
                "status": budget_check.final_status,
                "message": budget_check.message,
                "suggestion": budget_check.suggestion,
            }

        started = time.perf_counter()
        try:
            raw_output = spec.handler(args_dict)
        except Exception as exc:
            elapsed_s = max(0.0, time.perf_counter() - started)
            self._accounted_wall_clock_s += elapsed_s
            self._budget.record_spend(tool_calls=1, wall_clock_s=elapsed_s)
            self._tools_used.append(spec.name)
            error_msg = f"{type(exc).__name__}: {exc}"
            suggestion = (
                "Verifica los argumentos enviados a la herramienta o continúa "
                "usando el error estructurado sin abortar la corrida."
            )
            error_payload: dict[str, Any] = {
                "ok": False,
                "error_code": "tool_exception",
                "message": error_msg,
                "suggestion": suggestion,
            }
            self._trace.append(
                phase=self._phase,
                node=self._node_name,
                event_type="tool_call",
                status="error",
                input_data=args_dict,
                context_hash=self._context_hash,
                tools=(spec.name,),
                output_data=error_payload,
                latency_ms=elapsed_s * 1000.0,
                error_code="tool_exception",
                error_message=error_msg,
            )
            return error_payload

        elapsed_s = max(0.0, time.perf_counter() - started)
        self._accounted_wall_clock_s += elapsed_s
        self._budget.record_spend(tool_calls=1, wall_clock_s=elapsed_s)
        self._tools_used.append(spec.name)

        output_dict = dict(raw_output)
        tool_warnings: list[str] = []
        if spec.scan_output:
            source_label = output_dict.get("path") or args_dict.get("path") or f"tool:{spec.name}"
            cleaned, quarantined_count = _sanitize_tool_payload(
                output_dict,
                str(source_label),
                self._scanner,
                tool_warnings,
            )
            output_dict = dict(cleaned)
            if quarantined_count > 0:
                output_dict["quarantined_count"] = quarantined_count
                self._warnings.extend(tool_warnings)

        final_output = _apply_size_limit(output_dict, spec.max_response_chars)
        is_ok = bool(final_output.get("ok", True))
        raw_error_code = final_output.get("error_code")
        raw_message = final_output.get("message")

        self._trace.append(
            phase=self._phase,
            node=self._node_name,
            event_type="tool_call",
            status="ok" if is_ok else "error",
            input_data=args_dict,
            context_hash=self._context_hash,
            tools=(spec.name,),
            output_data=final_output,
            latency_ms=elapsed_s * 1000.0,
            error_code=str(raw_error_code) if not is_ok and raw_error_code is not None else None,
            error_message=str(raw_message) if not is_ok and raw_message is not None else None,
            warnings=tool_warnings,
        )
        return final_output


NodeHandler = Callable[[HarnessContext, Mapping[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True)
class NodeSpec:
    """Execution contract for a single factory node run through the harness."""

    name: str
    phase: str
    handler: NodeHandler
    allowed_tools: tuple[str, ...] = ()
    skill_allowed_tools: tuple[str, ...] | None = None
    estimated_turns: int = 1
    estimated_tool_calls: int = 0
    estimated_wall_clock_s: float = 0.0
    estimated_cost_usd: float = 0.0


@dataclass(frozen=True)
class HarnessResult:
    """Structured outcome returned by Harness.run(node, state)."""

    ok: bool
    status: str
    node: str
    phase: str
    output: dict[str, Any]
    context_hash: str
    trace_seq: int
    tools_used: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    error_code: str | None = None
    error_message: str | None = None
    suggestion: str | None = None
    handoff: ExhaustionHandoff | None = None


class Harness:
    """Single entry gate wrapping disk, tool, policy, budget, taint, and trace."""

    def __init__(
        self,
        *,
        paths: PathResolver,
        budget: BudgetManager,
        trace: TraceWriter,
        tools: Mapping[str, ToolSpec] | None = None,
        policy: PolicyEngine | None = None,
        taint_scanner: TaintScanner | None = None,
    ) -> None:
        self._paths = paths
        self._budget = budget
        self._trace = trace
        self._tools: dict[str, ToolSpec] = dict(tools) if tools is not None else {}
        self._policy = (
            policy if policy is not None else PolicyEngine(registered_tools=self._tools.keys())
        )
        self._scanner = taint_scanner if taint_scanner is not None else TaintScanner()

    def run(self, node: NodeSpec, state: Mapping[str, Any]) -> HarnessResult:
        """Execute a node through the harness without leaking raw exceptions."""
        state_snapshot = dict(state)
        context_hash = hash_canonical(state_snapshot)

        check = self._budget.check_before_spend(
            turns=node.estimated_turns,
            tool_calls=node.estimated_tool_calls,
            wall_clock_s=node.estimated_wall_clock_s,
            cost_usd=node.estimated_cost_usd,
        )
        if not check.allowed:
            status = check.final_status or "error.budget"
            handoff = self._budget.build_exhaustion_handoff(
                check=check,
                blocked_phase=node.phase,
                completed_phases=_extract_completed_phases(state_snapshot),
                blockers=(check.message,),
            )
            event = self._trace.append(
                phase=node.phase,
                node=node.name,
                event_type="budget_blocked",
                status=status,
                input_data={"keys": sorted(state_snapshot.keys())},
                context_hash=context_hash,
                output_data=handoff.to_dict(),
                error_code=check.error_code,
                error_message=check.message,
            )
            return HarnessResult(
                ok=False,
                status=status,
                node=node.name,
                phase=node.phase,
                output={},
                context_hash=context_hash,
                trace_seq=event.seq,
                error_code=check.error_code,
                error_message=check.message,
                suggestion=check.suggestion,
                handoff=handoff,
            )

        ctx = HarnessContext(
            node_name=node.name,
            phase=node.phase,
            context_hash=context_hash,
            agent_allowed_tools=node.allowed_tools,
            skill_allowed_tools=node.skill_allowed_tools,
            paths=self._paths,
            policy=self._policy,
            budget=self._budget,
            trace=self._trace,
            scanner=self._scanner,
            tools=self._tools,
        )

        started = time.perf_counter()
        try:
            raw_output = node.handler(ctx, state_snapshot)
        except Exception as exc:
            elapsed_s = max(0.0, time.perf_counter() - started)
            remaining_clock = max(0.0, elapsed_s - ctx.accounted_wall_clock_s)
            self._budget.record_spend(
                turns=node.estimated_turns,
                wall_clock_s=remaining_clock,
                cost_usd=ctx.cost_usd,
                prompt_tokens=ctx.prompt_tokens,
                cached_tokens=ctx.cached_tokens,
                completion_tokens=ctx.completion_tokens,
            )
            error_msg = f"{type(exc).__name__}: {exc}"
            event = self._trace.append(
                phase=node.phase,
                node=node.name,
                event_type="node_error",
                status="error",
                input_data={"keys": sorted(state_snapshot.keys())},
                context_hash=context_hash,
                tools=ctx.tools_used,
                output_data={},
                prompt_tokens=ctx.prompt_tokens,
                cached_tokens=ctx.cached_tokens,
                completion_tokens=ctx.completion_tokens,
                latency_ms=elapsed_s * 1000.0,
                cost_usd=ctx.cost_usd,
                error_code="node_exception",
                error_message=error_msg,
                warnings=ctx.warnings,
            )
            return HarnessResult(
                ok=False,
                status="error",
                node=node.name,
                phase=node.phase,
                output={},
                context_hash=context_hash,
                trace_seq=event.seq,
                tools_used=ctx.tools_used,
                warnings=ctx.warnings,
                error_code="node_exception",
                error_message=error_msg,
                suggestion="Inspecciona TRACE/run-*.jsonl para corregir el fallo del nodo.",
            )

        elapsed_s = max(0.0, time.perf_counter() - started)
        remaining_clock = max(0.0, elapsed_s - ctx.accounted_wall_clock_s)
        self._budget.record_spend(
            turns=node.estimated_turns,
            wall_clock_s=remaining_clock,
            cost_usd=ctx.cost_usd,
            prompt_tokens=ctx.prompt_tokens,
            cached_tokens=ctx.cached_tokens,
            completion_tokens=ctx.completion_tokens,
        )
        output_dict = dict(raw_output)
        event = self._trace.append(
            phase=node.phase,
            node=node.name,
            event_type="node_execution",
            status="ok",
            input_data={"keys": sorted(state_snapshot.keys())},
            context_hash=context_hash,
            tools=ctx.tools_used,
            output_data=output_dict,
            prompt_tokens=ctx.prompt_tokens,
            cached_tokens=ctx.cached_tokens,
            completion_tokens=ctx.completion_tokens,
            latency_ms=elapsed_s * 1000.0,
            cost_usd=ctx.cost_usd,
            warnings=ctx.warnings,
        )
        return HarnessResult(
            ok=True,
            status="ok",
            node=node.name,
            phase=node.phase,
            output=output_dict,
            context_hash=context_hash,
            trace_seq=event.seq,
            tools_used=ctx.tools_used,
            warnings=ctx.warnings,
        )
