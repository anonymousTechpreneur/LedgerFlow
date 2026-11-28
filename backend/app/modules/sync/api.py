"""Sync API: POST /sync for offline outbox replay.

Clients that were offline queue utterances in IndexedDB and replay them here
when connectivity is restored. The endpoint is idempotent: duplicate
client_request_id values are silently skipped.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.catalogue.service import CatalogueService
from app.modules.intelligence.pipeline import UtterancePipeline, UtteranceRequest, UtteranceResult
from app.modules.ledger.commit_service import CommitService
from app.modules.sessions.service import SessionService

router = APIRouter(prefix="/api/v1", tags=["sync"])


class SyncItem(BaseModel):
    """One queued utterance for replay."""

    firm_id: UUID
    text: str = Field(min_length=1, max_length=500)
    speech_source: str = "wispr_dictation"
    stt_confidence: float | None = None
    active_session_id: UUID | None = None
    active_session_version: int | None = None
    client_request_id: str = Field(min_length=8, max_length=64)


class SyncRequest(BaseModel):
    items: list[SyncItem] = Field(max_length=50)


class SyncItemResult(BaseModel):
    client_request_id: str
    outcome: str
    error: str | None = None


class SyncResponse(BaseModel):
    replayed: int
    results: list[SyncItemResult]


def _get_pipeline(request: Request, firm_id: UUID) -> UtterancePipeline:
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


@router.post("/sync", response_model=SyncResponse)
async def sync_outbox(
    body: SyncRequest,
    request: Request,
    principal: Principal = Depends(get_current_principal),
) -> Any:
    """Replay a batch of offline-queued utterances in order.

    Each item is processed sequentially to maintain ordering.
    Duplicate ``client_request_id`` values are detected inside the pipeline
    and return the existing session state (idempotent).
    """
    results: list[SyncItemResult] = []

    for item in body.items:
        pipeline = _get_pipeline(request, item.firm_id)
        utt_req = UtteranceRequest(
            text=item.text,
            speech_source=item.speech_source,
            stt_confidence=item.stt_confidence,
            active_session_id=item.active_session_id,
            active_session_version=item.active_session_version,
            client_request_id=item.client_request_id,
        )
        try:
            result: UtteranceResult = await pipeline.handle(utt_req, principal, item.firm_id)
            results.append(SyncItemResult(client_request_id=item.client_request_id, outcome=result.outcome))
        except Exception as exc:
            results.append(SyncItemResult(
                client_request_id=item.client_request_id,
                outcome="FAILED",
                error=str(exc)[:200],
            ))

    return SyncResponse(replayed=len(results), results=results)
