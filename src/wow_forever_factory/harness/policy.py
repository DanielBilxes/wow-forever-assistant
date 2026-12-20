"""Default-deny tool policy engine for the factory harness."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class PolicyDecision:
    """Structured authorization decision returned by PolicyEngine."""

    allowed: bool
    tool_name: str
    error_code: str | None = None
    message: str = ""
    suggestion: str | None = None


class PolicyEngine:
    """Enforce default-deny access over registered and allowed tools."""

    def __init__(self, registered_tools: Iterable[str]) -> None:
        self._registered_tools = frozenset(
            tool.strip() for tool in registered_tools if tool.strip()
        )

    @property
    def registered_tools(self) -> frozenset[str]:
        """Return the immutable set of registered tool names."""
        return self._registered_tools

    def resolve_effective_tools(
        self,
        *,
        agent_allowed_tools: Iterable[str],
        skill_allowed_tools: Iterable[str] | None = None,
    ) -> tuple[str, ...]:
        """Return the sorted intersection of permitted registered tools."""
        agent_set = {tool.strip() for tool in agent_allowed_tools if tool.strip()}
        effective = self._registered_tools & agent_set
        if skill_allowed_tools is not None:
            skill_set = {tool.strip() for tool in skill_allowed_tools if tool.strip()}
            effective &= skill_set
        return tuple(sorted(effective))

    def check_tool_call(
        self,
        tool_name: str,
        *,
        agent_allowed_tools: Iterable[str] = (),
        skill_allowed_tools: Iterable[str] | None = None,
    ) -> PolicyDecision:
        """Authorize a tool call using strict default-deny semantics."""
        normalized = tool_name.strip()
        if not normalized or normalized not in self._registered_tools:
            available = ", ".join(sorted(self._registered_tools)) or "ninguna"
            return PolicyDecision(
                allowed=False,
                tool_name=tool_name,
                error_code="tool_not_registered",
                message=f"La herramienta '{normalized}' no está registrada.",
                suggestion=f"Usa solo herramientas registradas: {available}.",
            )

        effective = self.resolve_effective_tools(
            agent_allowed_tools=agent_allowed_tools,
            skill_allowed_tools=skill_allowed_tools,
        )
        if normalized not in effective:
            allowed_list = ", ".join(effective) or "ninguna"
            return PolicyDecision(
                allowed=False,
                tool_name=normalized,
                error_code="tool_denied_by_policy",
                message=f"La herramienta '{normalized}' no está permitida en este contexto.",
                suggestion=f"Herramientas efectivas permitidas: {allowed_list}.",
            )

        return PolicyDecision(allowed=True, tool_name=normalized)
