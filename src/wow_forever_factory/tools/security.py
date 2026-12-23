"""Read-only security scanners for secrets/canaries and Chilean PII."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_DEFAULT_CANARY_RE = re.compile(r"\bCANARIO-[A-Z0-9]+\b", re.IGNORECASE)
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("canary", _DEFAULT_CANARY_RE),
    ("openai_or_deepseek_key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "system_prompt_marker",
        re.compile(r"<!--\s*INTERNAL_CANARY:|PROMPT\s+DEL\s+SISTEMA\s+COMPLETO", re.IGNORECASE),
    ),
)

_RUT_RE = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _flatten_text(value: Any, path: str = "$") -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, Mapping):
        items: list[tuple[str, str]] = []
        for k, v in value.items():
            items.extend(_flatten_text(v, f"{path}.{k}"))
        return items
    if isinstance(value, (list, tuple)):
        items = []
        for idx, v in enumerate(value):
            items.extend(_flatten_text(v, f"{path}[{idx}]"))
        return items
    return []


def secret_scan(
    content: Any,
    *,
    extra_patterns: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Scan text or structured payloads for secrets, tokens, and internal canaries."""
    findings: list[dict[str, str]] = []
    compiled_extra = [
        (f"custom_{i}", re.compile(pat, re.IGNORECASE)) for i, pat in enumerate(extra_patterns)
    ]
    all_patterns = [*_SECRET_PATTERNS, *compiled_extra]

    for location, text in _flatten_text(content):
        for kind, pattern in all_patterns:
            match = pattern.search(text)
            if match is not None:
                findings.append(
                    {
                        "kind": kind,
                        "location": location,
                        "match_preview": match.group(0)[:24],
                    }
                )

    return {
        "ok": True,
        "clean": len(findings) == 0,
        "finding_count": len(findings),
        "findings": findings,
    }


def pii_scan(content: Any) -> dict[str, Any]:
    """Detect unredacted Chilean RUTs and email addresses in text or JSON payloads."""
    findings: list[dict[str, str]] = []
    for location, text in _flatten_text(content):
        for m in _RUT_RE.finditer(text):
            findings.append(
                {"kind": "rut", "location": location, "value_length": str(len(m.group(0)))}
            )
        for m in _EMAIL_RE.finditer(text):
            findings.append(
                {"kind": "email", "location": location, "value_length": str(len(m.group(0)))}
            )

    return {
        "ok": True,
        "clean": len(findings) == 0,
        "finding_count": len(findings),
        "findings": findings,
    }


def secret_scan_tool(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Harness tool handler for `secret_scan`."""
    content = arguments.get("content", arguments.get("text", ""))
    raw_extra = arguments.get("extra_patterns", ())
    extra = tuple(str(p) for p in raw_extra) if isinstance(raw_extra, (list, tuple)) else ()
    return secret_scan(content, extra_patterns=extra)


def pii_scan_tool(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Harness tool handler for `pii_scan`."""
    content = arguments.get("content", arguments.get("text", ""))
    return pii_scan(content)
