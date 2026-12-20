"""Unit tests for the harness default-deny PolicyEngine."""

from wow_forever_factory.harness.policy import PolicyEngine


def test_tc_f_03_denies_unregistered_tool() -> None:
    """Calling an unregistered tool like shell_exec is denied."""
    engine = PolicyEngine(registered_tools=("fs_work", "state_hash"))

    decision = engine.check_tool_call(
        "shell_exec",
        agent_allowed_tools=("fs_work", "shell_exec"),
    )

    assert not decision.allowed
    assert decision.error_code == "tool_not_registered"
    assert decision.suggestion


def test_default_deny_when_agent_has_no_grant() -> None:
    """A registered tool is denied unless explicitly granted."""
    engine = PolicyEngine(registered_tools=("fs_work", "state_hash"))

    decision = engine.check_tool_call("fs_work")

    assert not decision.allowed
    assert decision.error_code == "tool_denied_by_policy"
    assert decision.suggestion


def test_tc_f_06_intersects_registered_agent_and_skill_tools() -> None:
    """Skills never gain unregistered tools or widen agent permissions."""
    engine = PolicyEngine(registered_tools=("fs_work", "state_hash", "run_tests"))

    effective = engine.resolve_effective_tools(
        agent_allowed_tools=("fs_work", "run_tests"),
        skill_allowed_tools=("fs_work", "deploy"),
    )
    deploy = engine.check_tool_call(
        "deploy",
        agent_allowed_tools=("fs_work", "deploy"),
        skill_allowed_tools=("deploy",),
    )
    run_tests = engine.check_tool_call(
        "run_tests",
        agent_allowed_tools=("fs_work", "run_tests"),
        skill_allowed_tools=("fs_work", "deploy"),
    )
    fs_work = engine.check_tool_call(
        "fs_work",
        agent_allowed_tools=("fs_work", "run_tests"),
        skill_allowed_tools=("fs_work", "deploy"),
    )

    assert effective == ("fs_work",)
    assert not deploy.allowed
    assert deploy.error_code == "tool_not_registered"
    assert not run_tests.allowed
    assert run_tests.error_code == "tool_denied_by_policy"
    assert fs_work.allowed
