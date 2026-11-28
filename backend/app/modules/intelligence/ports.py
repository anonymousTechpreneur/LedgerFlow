"""AgentRuntime port and task/run DTOs."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Generic, Literal, Protocol, TypeVar
from uuid import UUID

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class AgentTask(Generic[T]):
    """Typed specification for one structured LLM call."""

    agent: Literal["intent", "sql"]
    system_prompt: str
    user_prompt: str
    output_type: type[T]
    timeout_s: float
    schema_retries: int


@dataclass(frozen=True)
class AgentRun(Generic[T]):
    """Result and usage metadata from an AgentRuntime execution."""

    output: T
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cost_estimate: Decimal
    retries: int


class AgentRuntime(Protocol):
    """Port for executing structured LLM tasks.

    Invariants:
    - No tools that write; no DB access inside the runtime.
    - Records exactly one llm_call row per attempt via LlmCallRecorder.
    - Raises LLMNotConfiguredError or LLMFailedError; never returns partial output.
    """

    def is_configured(self, agent: str) -> bool:
        """Return True if the given agent ('intent' or 'sql') has a configured model."""
        ...

    def model_name(self, agent: str) -> str | None:
        """Return the configured model identifier for the given agent, if any."""
        ...

    async def run(
        self,
        task: AgentTask[T],
        business_id: UUID,
        run_id: UUID | None = None,
    ) -> AgentRun[T]:
        """Execute the task and return typed output."""
        ...
