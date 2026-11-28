"""Debug endpoints for inspecting pipeline runs, LLM calls, and audit logs."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.core.errors import NotFoundError
from app.db.models import AuditLog, LlmCall, PipelineRun
from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal

router = APIRouter(prefix="/api/v1/debug", tags=["debug"])


class RunSummary(BaseModel):
    """Summary of a pipeline run."""

    id: UUID
    firm_id: UUID
    session_id: UUID | None
    trace_id: str
    outcome: str
    duration_ms: int
    llm_calls: int
    cost_estimate: str
    created_at: datetime


class LlmCallView(BaseModel):
    """Recorded LLM call metadata."""

    id: UUID
    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    cost_estimate: str
    status: str
    error: str | None
    response: str


class RunDetail(RunSummary):
    """Detailed pipeline run including steps and LLM calls."""

    steps: list[dict[str, Any]]
    error: str | None
    calls: list[LlmCallView]


class AuditEntryView(BaseModel):
    """Audit log entry view."""

    id: UUID
    seq: int
    trace_id: str
    action: str
    entity_type: str
    entity_id: str
    data: dict[str, Any]
    hash: str
    created_at: datetime


def _ensure_debug_enabled(request: Request) -> None:
    if not request.app.state.container.settings.DEBUG_ENDPOINTS_ENABLED:
        raise NotFoundError("Debug endpoints are disabled.")


@router.get("/runs", response_model=list[RunSummary])
def list_runs(
    request: Request,
    session_id: UUID | None = None,
    limit: int = 20,
    principal: Principal = Depends(get_current_principal),
) -> list[RunSummary]:
    """List recent pipeline runs for the business."""
    _ensure_debug_enabled(request)
    db = request.state.db
    stmt = select(PipelineRun).where(PipelineRun.business_id == principal.business_id)
    if session_id is not None:
        stmt = stmt.where(PipelineRun.session_id == session_id)
    rows = db.scalars(stmt.order_by(PipelineRun.created_at.desc()).limit(min(limit, 100))).all()
    return [
        RunSummary(
            id=r.id,
            firm_id=r.firm_id,
            session_id=r.session_id,
            trace_id=r.trace_id,
            outcome=r.outcome,
            duration_ms=r.duration_ms,
            llm_calls=r.llm_calls,
            cost_estimate=str(r.cost_estimate),
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(
    run_id: UUID,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> RunDetail:
    """Get full pipeline run detail and linked LLM calls."""
    _ensure_debug_enabled(request)
    db = request.state.db
    run = db.scalar(
        select(PipelineRun).where(
            PipelineRun.id == run_id, PipelineRun.business_id == principal.business_id
        )
    )
    if run is None:
        raise NotFoundError("Pipeline run not found.")
    calls = db.scalars(
        select(LlmCall).where(LlmCall.run_id == run.id).order_by(LlmCall.created_at.asc())
    ).all()
    return RunDetail(
        id=run.id,
        firm_id=run.firm_id,
        session_id=run.session_id,
        trace_id=run.trace_id,
        outcome=run.outcome,
        duration_ms=run.duration_ms,
        llm_calls=run.llm_calls,
        cost_estimate=str(run.cost_estimate),
        created_at=run.created_at,
        steps=list(run.steps),
        error=run.error,
        calls=[
            LlmCallView(
                id=c.id,
                agent=c.agent,
                model=c.model,
                input_tokens=c.input_tokens,
                output_tokens=c.output_tokens,
                latency_ms=c.latency_ms,
                cost_estimate=str(c.cost_estimate),
                status=c.status,
                error=c.error,
                response=c.response,
            )
            for c in calls
        ],
    )


@router.get("/audit", response_model=list[AuditEntryView])
def list_audit(
    request: Request,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    principal: Principal = Depends(get_current_principal),
) -> list[AuditEntryView]:
    """List audit log entries for the business."""
    _ensure_debug_enabled(request)
    db = request.state.db
    stmt = select(AuditLog).where(AuditLog.business_id == principal.business_id)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    rows = db.scalars(stmt.order_by(AuditLog.seq.desc()).limit(min(limit, 200))).all()
    return [
        AuditEntryView(
            id=r.id,
            seq=r.seq,
            trace_id=r.trace_id,
            action=r.action,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            data=r.data,
            hash=r.hash,
            created_at=r.created_at,
        )
        for r in rows
    ]
