"""Pluggable Tool and LLMAdapter contracts for AgentOS."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class LLMPlan(BaseModel):
    """Structured next-step plan returned by an LLMAdapter."""

    tool: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    done: bool = False
    final_answer: str | None = None
    cost_usd: float = 0.0


@runtime_checkable
class Tool(Protocol):
    """Contract for any tool executed by AgentOS workers."""

    name: str
    is_side_effect: bool

    async def execute(self, args: dict[str, Any], idempotency_key: str) -> dict[str, Any]: ...


@runtime_checkable
class LLMAdapter(Protocol):
    """Contract for planning the next step given run input and step history."""

    async def plan_next_step(
        self,
        agent_name: str,
        input_payload: dict[str, Any],
        history: list[dict[str, Any]],
    ) -> LLMPlan: ...


class LLMError(ValueError):
    """Raised when an LLMAdapter cannot produce a plan."""

    def __init__(
        self, message: str, *, retryable: bool, retry_after_s: float | None = None
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after_s = retry_after_s


class ToolNotFoundError(KeyError):
    """Raised when a requested tool is not registered."""


class ToolRegistry:
    """In-memory registry mapping tool names to Tool implementations."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """Register a tool instance by its unique name."""
        if not tool.name:
            raise ValueError("Tool name must be non-empty")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        """Return a registered tool or raise ToolNotFoundError."""
        if name not in self._tools:
            raise ToolNotFoundError(f"Tool '{name}' is not registered")
        return self._tools[name]

    def list_names(self) -> list[str]:
        """Return sorted list of registered tool names."""
        return sorted(self._tools.keys())
