"""Recorders for pipeline_run and llm_call observability tables."""

from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.tracing import get_trace_id
from app.db.models import LlmCall, PipelineRun


class RunRecorder:
    """Persists pipeline_run rows."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def start(
        self,
        run_id: UUID,
        business_id: UUID,
        firm_id: UUID,
        session_id: UUID | None,
        utterance_id: UUID | None,
    ) -> PipelineRun:
        """Persist the run identity before LLM-call rows refer to it."""
        row = PipelineRun(
            id=run_id,
            business_id=business_id,
            firm_id=firm_id,
            session_id=session_id,
            utterance_id=utterance_id,
            trace_id=get_trace_id(),
            outcome="RUNNING",
            steps=[],
            duration_ms=0,
            llm_calls=0,
            cost_estimate=Decimal("0"),
        )
        self._db.add(row)
        self._db.flush()
        return row

    def record(
        self,
        run_id: UUID,
        business_id: UUID,
        firm_id: UUID,
        session_id: UUID | None,
        utterance_id: UUID | None,
        outcome: str,
        steps: list[dict[str, Any]],
        duration_ms: int,
        error: str | None = None,
        llm_calls: int = 0,
        cost_estimate: Decimal = Decimal("0"),
    ) -> PipelineRun:
        """Insert a PipelineRun record."""
        row = self._db.get(PipelineRun, run_id)
        if row is None:
            row = PipelineRun(
                id=run_id,
                business_id=business_id,
                firm_id=firm_id,
                session_id=session_id,
                utterance_id=utterance_id,
                trace_id=get_trace_id(),
                outcome=outcome,
                steps=steps,
                duration_ms=duration_ms,
                error=error,
                llm_calls=llm_calls,
                cost_estimate=cost_estimate,
            )
            self._db.add(row)
        else:
            row.session_id = session_id
            row.utterance_id = utterance_id
            row.trace_id = get_trace_id()
            row.outcome = outcome
            row.steps = steps
            row.duration_ms = duration_ms
            row.error = error
            row.llm_calls = llm_calls
            row.cost_estimate = cost_estimate
        self._db.flush()
        return row


class LlmCallRecorder:
    """Persists llm_call rows (called only by AgentRuntime wrapper)."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def record(
        self,
        run_id: UUID | None,
        business_id: UUID,
        agent: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        response: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        cost_estimate: Decimal,
        status: str,
        error: str | None = None,
    ) -> LlmCall:
        """Insert an LlmCall record."""
        sha = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()
        row = LlmCall(
            id=uuid.uuid4(),
            run_id=run_id,
            business_id=business_id,
            agent=agent,
            model=model,
            system_prompt_sha=sha,
            user_prompt=user_prompt,
            response=response,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            cost_estimate=cost_estimate,
            status=status,
            error=error,
        )
        self._db.add(row)
        self._db.flush()
        return row
