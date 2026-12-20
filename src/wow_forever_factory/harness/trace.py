"""Append-only JSONL trace writer with PII redaction and tool cross-checks."""

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_RUT_PATTERN = re.compile(r"(?<![\w-])(?:\d{1,2}\.\d{3}\.\d{3}|\d{7,8})-[0-9Kk](?![\w-])")
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def hash_canonical(payload: Any) -> str:
    """Return a deterministic SHA-256 hex digest for JSON-compatible data."""
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def redact_pii(text: str) -> str:
    """Redact Chilean RUT values and email addresses from text."""
    redacted = _RUT_PATTERN.sub("[RUT_REDACTED]", text)
    return _EMAIL_PATTERN.sub("[EMAIL_REDACTED]", redacted)


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact_pii(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _sanitize_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, Path):
        return redact_pii(str(value))
    return redact_pii(str(value))


@dataclass(frozen=True)
class TraceEvent:
    """Single JSONL trace record emitted per harness iteration."""

    seq: int
    timestamp: str
    run_id: str
    phase: str
    node: str
    event_type: str
    status: str
    input_data: dict[str, Any]
    context_hash: str
    tools: tuple[str, ...]
    output_data: dict[str, Any]
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    latency_ms: float
    cost_usd: float
    error_code: str | None = None
    error_message: str | None = None
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize the trace event to a JSON-ready dictionary."""
        return {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "run_id": self.run_id,
            "phase": self.phase,
            "node": self.node,
            "event_type": self.event_type,
            "status": self.status,
            "input": self.input_data,
            "context_hash": self.context_hash,
            "tools": list(self.tools),
            "output": self.output_data,
            "tokens": {
                "prompt": self.prompt_tokens,
                "cached": self.cached_tokens,
                "completion": self.completion_tokens,
            },
            "latency_ms": self.latency_ms,
            "cost_usd": self.cost_usd,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TraceEvent":
        """Reconstruct a TraceEvent from its persisted JSON object."""
        tokens = data.get("tokens", {})
        if not isinstance(tokens, Mapping):
            tokens = {}
        raw_tools = data.get("tools", ())
        tools = tuple(str(item) for item in raw_tools) if isinstance(raw_tools, list) else ()
        raw_warnings = data.get("warnings", ())
        warnings = (
            tuple(str(item) for item in raw_warnings) if isinstance(raw_warnings, list) else ()
        )
        raw_input = data.get("input", {})
        input_data = dict(raw_input) if isinstance(raw_input, Mapping) else {}
        raw_output = data.get("output", {})
        output_data = dict(raw_output) if isinstance(raw_output, Mapping) else {}
        error_code = data.get("error_code")
        error_message = data.get("error_message")

        return cls(
            seq=int(data["seq"]),
            timestamp=str(data["timestamp"]),
            run_id=str(data["run_id"]),
            phase=str(data["phase"]),
            node=str(data["node"]),
            event_type=str(data["event_type"]),
            status=str(data["status"]),
            input_data=input_data,
            context_hash=str(data["context_hash"]),
            tools=tools,
            output_data=output_data,
            prompt_tokens=int(tokens.get("prompt", 0)),
            cached_tokens=int(tokens.get("cached", 0)),
            completion_tokens=int(tokens.get("completion", 0)),
            latency_ms=float(data.get("latency_ms", 0.0)),
            cost_usd=float(data.get("cost_usd", 0.0)),
            error_code=str(error_code) if error_code is not None else None,
            error_message=str(error_message) if error_message is not None else None,
            warnings=warnings,
        )


class TraceWriter:
    """Append redacted iteration events to a run JSONL trace file."""

    def __init__(self, trace_path: Path, run_id: str) -> None:
        self._trace_path = trace_path
        self._run_id = run_id
        self._trace_path.parent.mkdir(parents=True, exist_ok=True)
        self._next_seq = self._discover_next_seq()

    @property
    def trace_path(self) -> Path:
        """Return the destination JSONL trace path."""
        return self._trace_path

    @property
    def run_id(self) -> str:
        """Return the run identifier attached to emitted events."""
        return self._run_id

    def append(
        self,
        *,
        phase: str,
        node: str,
        event_type: str,
        status: str,
        input_data: Mapping[str, Any] | None = None,
        context_hash: str,
        tools: Iterable[str] = (),
        output_data: Mapping[str, Any] | None = None,
        prompt_tokens: int = 0,
        cached_tokens: int = 0,
        completion_tokens: int = 0,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
        error_code: str | None = None,
        error_message: str | None = None,
        warnings: Iterable[str] = (),
    ) -> TraceEvent:
        """Redact sensitive data, assign the next sequence number, and persist one JSON line."""
        sanitized_input = _sanitize_value(dict(input_data) if input_data is not None else {})
        sanitized_output = _sanitize_value(dict(output_data) if output_data is not None else {})
        sanitized_warnings = tuple(redact_pii(item) for item in warnings)
        sanitized_error = redact_pii(error_message) if error_message is not None else None

        event = TraceEvent(
            seq=self._next_seq,
            timestamp=datetime.now(UTC).isoformat(),
            run_id=self._run_id,
            phase=phase,
            node=node,
            event_type=event_type,
            status=status,
            input_data=sanitized_input,
            context_hash=context_hash,
            tools=tuple(tools),
            output_data=sanitized_output,
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            error_code=error_code,
            error_message=sanitized_error,
            warnings=sanitized_warnings,
        )
        line = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
        with self._trace_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(f"{line}\n")
            handle.flush()

        self._next_seq += 1
        return event

    def read_events(self) -> list[TraceEvent]:
        """Read all valid TraceEvent records currently stored in the JSONL file."""
        if not self._trace_path.exists():
            return []
        events: list[TraceEvent] = []
        with self._trace_path.open("r", encoding="utf-8") as handle:
            for raw_line in handle:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                payload = json.loads(stripped)
                if isinstance(payload, Mapping):
                    events.append(TraceEvent.from_dict(payload))
        return events

    def has_tool_call(self, tool_name: str, *, require_ok: bool = False) -> bool:
        """Return True if a tool_call event recorded the given tool name."""
        for event in self.read_events():
            if event.event_type != "tool_call":
                continue
            if require_ok and event.status != "ok":
                continue
            if tool_name in event.tools:
                return True
        return False

    def verify_claimed_tools(
        self,
        claimed_tools: Iterable[str],
        *,
        require_ok: bool = False,
    ) -> list[str]:
        """Return claimed tool names lacking a matching tool_call record in the trace."""
        missing: list[str] = []
        seen: set[str] = set()
        for name in claimed_tools:
            normalized = name.strip()
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            if not self.has_tool_call(normalized, require_ok=require_ok):
                missing.append(normalized)
        return missing

    def _discover_next_seq(self) -> int:
        if not self._trace_path.exists():
            return 1
        last_seq = 0
        with self._trace_path.open("r", encoding="utf-8") as handle:
            for line_index, raw_line in enumerate(handle, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    payload = json.loads(stripped)
                except json.JSONDecodeError:
                    last_seq = max(last_seq, line_index)
                    continue
                if isinstance(payload, Mapping) and isinstance(payload.get("seq"), int):
                    last_seq = max(last_seq, int(payload["seq"]))
                else:
                    last_seq = max(last_seq, line_index)
        return last_seq + 1
