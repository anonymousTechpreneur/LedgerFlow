"""Sessions API router."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.domain.session_states import SessionEvent
from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.catalogue.service import CatalogueService
from app.modules.ledger.commit_service import CommitService
from app.modules.ledger.schemas import TransactionView
from app.modules.sessions.schemas import (
    SessionConfirmRequest,
    SessionCreateRequest,
    SessionOpsRequest,
    SessionSummary,
    SessionVersionRequest,
    SessionView,
)
from app.modules.sessions.service import SessionService

router = APIRouter(prefix="/api/v1", tags=["sessions"])


def _cat(request: Request) -> CatalogueService:
    c = request.app.state.container
    return CatalogueService(db=request.state.db, cipher=c.cipher, match_cache=c.match_cache)


def get_session_service(request: Request) -> SessionService:
    """Resolve SessionService."""
    c = request.app.state.container
    return SessionService(db=request.state.db, settings=c.settings, clock=c.clock, catalogue=_cat(request))


def get_commit_service(request: Request) -> CommitService:
    """Resolve CommitService."""
    c = request.app.state.container
    return CommitService(db=request.state.db, settings=c.settings, clock=c.clock, catalogue=_cat(request))


@router.get("/firms/{firm_id}/sessions", response_model=list[SessionSummary])
def list_sessions(
    firm_id: UUID,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> list[SessionSummary]:
    """List open sessions for a firm."""
    return svc.list_open_sessions(principal.business_id, firm_id)


@router.post("/firms/{firm_id}/sessions", response_model=SessionView, status_code=201)
def create_session(
    firm_id: UUID,
    body: SessionCreateRequest,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> SessionView:
    """Create a manual draft session."""
    return svc.create_session(
        business_id=principal.business_id,
        firm_id=firm_id,
        kind=body.kind,
        party_id=body.party_id,
        auth_session_id=principal.auth_session_id,
    )


@router.get("/sessions/{session_id}", response_model=SessionView)
def get_session(
    session_id: UUID,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> SessionView:
    """Get a single draft session."""
    return svc.get_session(principal.business_id, session_id)


@router.post("/sessions/{session_id}/ops", response_model=SessionView)
def apply_ops(
    session_id: UUID,
    body: SessionOpsRequest,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> SessionView:
    """Apply manual DraftOps to a session."""
    return svc.apply_ops(
        business_id=principal.business_id,
        session_id=session_id,
        expected_version=body.expected_version,
        ops=body.ops,
        source="MANUAL",
    )


@router.post("/sessions/{session_id}/pause", response_model=SessionView)
def pause_session(
    session_id: UUID,
    body: SessionVersionRequest,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> SessionView:
    """Pause a draft session."""
    return svc.transition(principal.business_id, session_id, body.expected_version, SessionEvent.PAUSE)


@router.post("/sessions/{session_id}/resume", response_model=SessionView)
def resume_session(
    session_id: UUID,
    body: SessionVersionRequest,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> SessionView:
    """Resume a paused draft session."""
    return svc.transition(principal.business_id, session_id, body.expected_version, SessionEvent.RESUME)


@router.post("/sessions/{session_id}/cancel", response_model=SessionView)
def cancel_session(
    session_id: UUID,
    body: SessionVersionRequest,
    principal: Principal = Depends(get_current_principal),
    svc: SessionService = Depends(get_session_service),
) -> SessionView:
    """Cancel a draft session."""
    return svc.transition(principal.business_id, session_id, body.expected_version, SessionEvent.CANCEL)


@router.post("/sessions/{session_id}/confirm", response_model=dict[str, object])
def confirm_session(
    session_id: UUID,
    body: SessionConfirmRequest,
    principal: Principal = Depends(get_current_principal),
    commit_svc: CommitService = Depends(get_commit_service),
    sess_svc: SessionService = Depends(get_session_service),
) -> dict[str, object]:
    """Confirm and atomically commit a READY draft session."""
    txn: TransactionView = commit_svc.commit_session(
        business_id=principal.business_id,
        actor_user_id=principal.user_id,
        session_id=session_id,
        expected_version=body.expected_version,
        acknowledged_warnings=body.acknowledged_warnings,
    )
    session = sess_svc.get_session(principal.business_id, session_id)
    return {"transaction": txn.model_dump(mode="json"), "session": session.model_dump(mode="json")}
