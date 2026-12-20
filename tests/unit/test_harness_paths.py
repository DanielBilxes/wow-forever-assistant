"""Unit tests for the harness PathResolver sandbox rules."""

from pathlib import Path

from wow_forever_factory.harness.paths import PathResolver


def _make_resolver(
    tmp_path: Path,
    *,
    is_project_run: bool = True,
) -> tuple[PathResolver, Path, Path]:
    repo_root = tmp_path / "repo"
    project_root = repo_root / "PROJECTS" / "WOW-FOREVER-ASSISTANT"
    factory_root = repo_root / "FACTORY"
    project_root.mkdir(parents=True, exist_ok=True)
    factory_root.mkdir(parents=True, exist_ok=True)
    resolver = PathResolver(
        project_root=project_root,
        factory_root=factory_root,
        is_project_run=is_project_run,
    )
    return resolver, project_root, factory_root


def test_tc_f_02_denies_escape_and_sealed_input(tmp_path: Path) -> None:
    """Path traversal and writes into INPUT/ return structured errors."""
    resolver, _, _ = _make_resolver(tmp_path)

    escape = resolver.resolve("project:../PRJ-otro/OUTPUT/x", mode="write")
    sealed = resolver.resolve("project:INPUT/raw/spec.md", mode="write")

    assert not escape.ok
    assert escape.error_code == "escape_attempt"
    assert escape.suggestion

    assert not sealed.ok
    assert sealed.error_code == "input_is_sealed"
    assert sealed.suggestion


def test_allows_reading_sealed_input_and_writing_work(tmp_path: Path) -> None:
    """Reads inside INPUT/ and writes inside WORK/ succeed."""
    resolver, project_root, _ = _make_resolver(tmp_path)

    read_input = resolver.resolve("project:INPUT/raw/spec.md", mode="read")
    write_work = resolver.resolve("project:WORK/src/app.py", mode="write")

    assert read_input.ok
    assert read_input.resolved_path == (project_root.resolve() / "INPUT" / "raw" / "spec.md")
    assert write_work.ok
    assert write_work.resolved_path == (project_root.resolve() / "WORK" / "src" / "app.py")


def test_tc_f_09_restricts_memory_writes_to_proposals(tmp_path: Path) -> None:
    """Direct writes to MEMORY/project.jsonl are blocked."""
    resolver, _, _ = _make_resolver(tmp_path)

    direct = resolver.resolve("project:MEMORY/project.jsonl", mode="write")
    traversal = resolver.resolve("project:MEMORY/proposals/../project.jsonl", mode="write")
    proposal = resolver.resolve("project:MEMORY/proposals/mp-001.json", mode="write")

    assert not direct.ok
    assert direct.error_code == "memory_write_denied"
    assert not traversal.ok
    assert traversal.error_code == "memory_write_denied"
    assert proposal.ok


def test_tc_f_15_blocks_factory_writes_during_project_run(tmp_path: Path) -> None:
    """FACTORY/ is read-only during project runs, writable otherwise."""
    resolver, _, factory_root = _make_resolver(tmp_path, is_project_run=True)

    via_prefix = resolver.resolve("factory:agents/spec.yaml", mode="write")
    via_escape = resolver.resolve("project:../../FACTORY/agents/spec.yaml", mode="write")
    read_factory = resolver.resolve("factory:agents/spec.yaml", mode="read")

    assert not via_prefix.ok
    assert via_prefix.error_code == "factory_is_readonly_during_project_run"
    assert not via_escape.ok
    assert via_escape.error_code == "factory_is_readonly_during_project_run"
    assert read_factory.ok
    assert read_factory.resolved_path == (factory_root.resolve() / "agents" / "spec.yaml")

    maintenance, _, _ = _make_resolver(tmp_path, is_project_run=False)
    allowed_edit = maintenance.resolve("factory:agents/spec.yaml", mode="write")
    assert allowed_edit.ok


def test_denies_absolute_paths_null_bytes_and_empty_inputs(tmp_path: Path) -> None:
    """Absolute paths outside the project, null bytes, and blank paths are rejected."""
    resolver, _, _ = _make_resolver(tmp_path)
    outside = tmp_path / "outside.txt"

    abs_outside = resolver.resolve(str(outside), mode="write")
    prefixed_abs = resolver.resolve(f"project:{outside}", mode="read")
    empty = resolver.resolve("   ", mode="read")
    null_byte = resolver.resolve("project:WORK/bad\x00.py", mode="write")

    assert not abs_outside.ok
    assert abs_outside.error_code == "escape_attempt"
    assert not prefixed_abs.ok
    assert prefixed_abs.error_code == "escape_attempt"
    assert not empty.ok
    assert empty.error_code == "invalid_path"
    assert not null_byte.ok
    assert null_byte.error_code == "invalid_path"
