"""FakeRuntime adapter loading deterministic envelopes from YAML fixtures."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any, TypeVar
from uuid import UUID

import yaml
from pydantic import BaseModel

from app.core.errors import LLMFailedError
from app.domain.text import normalize
from app.modules.intelligence.ports import AgentRun, AgentTask

T = TypeVar("T", bound=BaseModel)


class FakeRuntime:
    """Deterministic AgentRuntime backed by tests/fixtures/fake_llm.yaml."""

    def __init__(self, fixtures_path: Path) -> None:
        self._path = fixtures_path
        self._fixtures: dict[str, dict[str, Any]] = {}
        if fixtures_path.exists():
            raw = yaml.safe_load(fixtures_path.read_text(encoding="utf-8")) or {}
            for key, val in raw.get("utterances", {}).items():
                self._fixtures[normalize(str(key))] = val

    def is_configured(self, agent: str) -> bool:
        """FakeRuntime is configured for both intent and sql in test mode."""
        return agent in ("intent", "sql")

    def model_name(self, agent: str) -> str | None:
        """Return synthetic model name."""
        return "fake:demo"

    async def run(
        self,
        task: AgentTask[T],
        business_id: UUID,
        run_id: UUID | None = None,
    ) -> AgentRun[T]:
        """Look up normalised utterance in YAML fixtures and validate against output_type."""
        utterance = self._extract_utterance(task.user_prompt)
        norm = normalize(utterance)
        payload = self._fixtures.get(norm)
        if payload is None:
            raise LLMFailedError(
                f"No FakeRuntime fixture for normalised utterance: {norm!r}",
                details={"utterance_norm": norm},
            )
        parsed = task.output_type.model_validate(payload)
        return AgentRun(
            output=parsed,
            model="fake:demo",
            input_tokens=50,
            output_tokens=30,
            latency_ms=5,
            cost_estimate=Decimal("0"),
            retries=0,
        )

    @staticmethod
    def _extract_utterance(user_prompt: str) -> str:
        start_tag = "<utterance>"
        end_tag = "</utterance>"
        if start_tag in user_prompt and end_tag in user_prompt:
            s = user_prompt.index(start_tag) + len(start_tag)
            e = user_prompt.index(end_tag, s)
            return user_prompt[s:e].strip()
        return user_prompt.strip()
