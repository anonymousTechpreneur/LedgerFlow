"""DisabledRuntime adapter used when no LLM model is configured."""

from __future__ import annotations

from typing import TypeVar
from uuid import UUID

from pydantic import BaseModel

from app.core.errors import LLMNotConfiguredError
from app.modules.intelligence.ports import AgentRun, AgentTask

T = TypeVar("T", bound=BaseModel)


class DisabledRuntime:
    """AgentRuntime that reports unconfigured and raises LLMNotConfiguredError."""

    def is_configured(self, agent: str) -> bool:
        """Always False."""
        return False

    def model_name(self, agent: str) -> str | None:
        """Always None."""
        return None

    async def run(
        self,
        task: AgentTask[T],
        business_id: UUID,
        run_id: UUID | None = None,
    ) -> AgentRun[T]:
        """Raise LLMNotConfiguredError immediately."""
        raise LLMNotConfiguredError("LLM is not configured. Set LLM_INTENT_MODEL and provider key.")
