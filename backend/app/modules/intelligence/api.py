"""Intelligence API router: POST /utterances and POST /clarifications/{id}/answer."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.catalogue.service import CatalogueService
from app.modules.intelligence.pipeline import UtterancePipeline, UtteranceRequest, UtteranceResult
from app.modules.ledger.commit_service import CommitService
from app.modules.sessions.service import SessionService

router = APIRouter(prefix="/api/v1", tags=["intelligence"])


class ClarificationAnswerRequest(BaseModel):
    """Answer an open clarification by option_key or value_text."""

    option_key: str | None = None
    value_text: str | None = None
    unit: str | None = None


def get_pipeline(request: Request) -> UtterancePipeline:
    """Resolve UtterancePipeline from container + request DB session."""
    c = request.app.state.container
    db = request.state.db
    cat = CatalogueService(db=db, cipher=c.cipher, match_cache=c.match_cache)
    sess = SessionService(db=db, settings=c.settings, clock=c.clock, catalogue=cat)
    commit = CommitService(db=db, settings=c.settings, clock=c.clock, catalogue=cat)
    query_svc = c.query_service_factory(db) if c.query_service_factory else None
    runtime = c.runtime_factory(db)
    return UtterancePipeline(
        db=db,
        settings=c.settings,
        clock=c.clock,
        catalogue=cat,
        sessions=sess,
        commit_svc=commit,
        runtime=runtime,
        query_svc=query_svc,
    )


@router.post("/firms/{firm_id}/utterances", response_model=UtteranceResult)
async def submit_utterance(
    firm_id: UUID,
    body: UtteranceRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
    pipeline: UtterancePipeline = Depends(get_pipeline),
) -> UtteranceResult:
    """Process a spoken or typed utterance through the cost-aware pipeline."""
    c = request.app.state.container
    c.rate_limiter.check(f"utt:{principal.user_id}", c.settings.RATE_LIMIT_UTTERANCES_PER_MIN)
    return await pipeline.handle(body, principal, firm_id)


@router.post("/clarifications/{clarification_id}/answer", response_model=UtteranceResult)
async def answer_clarification(
    clarification_id: UUID,
    body: ClarificationAnswerRequest,
    principal: Principal = Depends(get_current_principal),
    pipeline: UtterancePipeline = Depends(get_pipeline),
) -> UtteranceResult:
    """Answer an open clarification deterministically (0 LLM calls)."""
    return await pipeline.answer_clarification(
        clarification_id=clarification_id,
        principal=principal,
        option_key=body.option_key,
        value_text=body.value_text,
        unit=body.unit,
    )
