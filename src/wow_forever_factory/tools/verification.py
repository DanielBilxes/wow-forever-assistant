"""Controlled verification tool handlers for `run_tests` and `e2e_browser`."""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def run_tests_tool(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Run pytest in a controlled subprocess against an explicit target path."""
    target = str(arguments.get("target", "tests/unit")).strip()
    if ".." in Path(target).parts:
        return {
            "ok": False,
            "error_code": "invalid_target",
            "message": "No se permiten rutas con '..' en 'target'.",
        }
    timeout_s = float(arguments.get("timeout_s", 60.0))
    cmd = [sys.executable, "-m", "pytest", "-q", target]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "target": target,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


def e2e_browser_tool(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Perform a lightweight HTTP E2E probe against a local web server URL."""
    base_url = str(arguments.get("base_url", "")).strip().rstrip("/")
    if not base_url.startswith(("http://127.0.0.1:", "http://localhost:")):
        return {
            "ok": False,
            "error_code": "disallowed_host",
            "message": "Solo se permiten URLs locales (127.0.0.1 o localhost).",
        }
    path = str(arguments.get("path", "/health")).strip()
    if not path.startswith("/"):
        path = f"/{path}"
    method = str(arguments.get("method", "GET")).strip().upper()
    payload = arguments.get("json_body")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}

    req = urllib.request.Request(f"{base_url}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return {
                "ok": True,
                "status_code": int(resp.status),
                "content_type": str(resp.headers.get("Content-Type", "")),
                "body_preview": raw[:2000],
            }
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return {
            "ok": True,
            "status_code": int(exc.code),
            "content_type": str(exc.headers.get("Content-Type", "")),
            "body_preview": raw[:2000],
        }
