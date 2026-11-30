"""Database repository for draft sessions, draft events, and clarifications."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import ClarificationRow, DraftEvent, DraftSession


class SessionRepository:
    """Data access for draft_session, draft_event, and clarification."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_open_sessions(self, business_id: UUID, firm_id: UUID) -> list[DraftSession]:
        """List DRAFT, PAUSED, and READY sessions for a firm."""
        return list(
            self._db.scalars(
                select(DraftSession)
                .where(
                    DraftSession.business_id == business_id,
                    DraftSession.firm_id == firm_id,
                    DraftSession.status.in_(["DRAFT", "PAUSED", "READY"]),
                )
                .order_by(DraftSession.updated_at.desc())
            ).all()
        )

    def get_session(
        self, business_id: UUID, session_id: UUID, for_update: bool = False
    ) -> DraftSession | None:
        """Fetch a draft session scoped to business_id."""
        stmt = select(DraftSession).where(
            DraftSession.id == session_id,
            DraftSession.business_id == business_id,
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self._db.scalar(stmt)

    def create_session(
        self,
        business_id: UUID,
        firm_id: UUID,
        kind: str,
        status: str,
        draft_json: dict[str, Any],
        party_id: UUID | None,
        auth_session_id: UUID | None,
        now: datetime,
    ) -> DraftSession:
        """Insert a new draft session."""
        row = DraftSession(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            firm_id=firm_id,
            kind=kind,
            status=status,
            version=1,
            draft=draft_json,
            party_id=party_id,
            created_by_auth_session=auth_session_id,
            updated_at=now,
        )
        self._db.add(row)
        self._db.flush()
        return row

    def append_event(
        self,
        session_id: UUID,
        ops: list[dict[str, Any]],
        source: str,
        utterance_id: UUID | None,
        run_id: UUID | None,
        now: datetime,
    ) -> DraftEvent:
        """Append a DraftEvent with sequential seq."""
        max_seq = self._db.scalar(
            select(func.coalesce(func.max(DraftEvent.seq), 0)).where(
                DraftEvent.session_id == session_id
            )
        )
        seq = int(max_seq or 0) + 1
        ev = DraftEvent(
            id=uuid.uuid4(),
            created_at=now,
            session_id=session_id,
            seq=seq,
            ops=ops,
            source=source,
            utterance_id=utterance_id,
            run_id=run_id,
        )
        self._db.add(ev)
        self._db.flush()
        return ev

    def get_open_clarification_for_session(
        self, business_id: UUID, session_id: UUID
    ) -> ClarificationRow | None:
        """Return the open clarification for a session, if any."""
        return self._db.scalar(
            select(ClarificationRow)
            .where(
                ClarificationRow.business_id == business_id,
                ClarificationRow.session_id == session_id,
                ClarificationRow.status == "OPEN",
            )
            .order_by(ClarificationRow.created_at.desc())
            .limit(1)
        )

    def get_open_clarification_for_auth(
        self, business_id: UUID, auth_session_id: UUID
    ) -> ClarificationRow | None:
        """Return an open session-less clarification for this auth session."""
        return self._db.scalar(
            select(ClarificationRow)
            .where(
                ClarificationRow.business_id == business_id,
                ClarificationRow.auth_session_id == auth_session_id,
                ClarificationRow.session_id.is_(None),
                ClarificationRow.status == "OPEN",
            )
            .order_by(ClarificationRow.created_at.desc())
            .limit(1)
        )

    def get_clarification(
        self, business_id: UUID, clarification_id: UUID, for_update: bool = False
    ) -> ClarificationRow | None:
        """Fetch a clarification by id scoped to business_id."""
        stmt = select(ClarificationRow).where(
            ClarificationRow.id == clarification_id,
            ClarificationRow.business_id == business_id,
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return self._db.scalar(stmt)

    def cancel_open_clarifications(
        self,
        business_id: UUID,
        session_id: UUID | None,
        auth_session_id: UUID | None,
        now: datetime,
    ) -> None:
        """Mark any open clarifications for the session or auth session as CANCELLED."""
        if session_id is not None:
            rows = self._db.scalars(
                select(ClarificationRow).where(
                    ClarificationRow.business_id == business_id,
                    ClarificationRow.session_id == session_id,
                    ClarificationRow.status == "OPEN",
                )
            ).all()
            for r in rows:
                r.status = "CANCELLED"
                r.answered_at = now
        if auth_session_id is not None:
            rows = self._db.scalars(
                select(ClarificationRow).where(
                    ClarificationRow.business_id == business_id,
                    ClarificationRow.auth_session_id == auth_session_id,
                    ClarificationRow.session_id.is_(None),
                    ClarificationRow.status == "OPEN",
                )
            ).all()
            for r in rows:
                r.status = "CANCELLED"
                r.answered_at = now

    def create_clarification(
        self,
        business_id: UUID,
        firm_id: UUID,
        session_id: UUID | None,
        auth_session_id: UUID | None,
        kind: str,
        payload: dict[str, Any],
        now: datetime,
    ) -> ClarificationRow:
        """Cancel prior open clarifications for scope and insert a new OPEN one."""
        self.cancel_open_clarifications(business_id, session_id, auth_session_id, now)
        row = ClarificationRow(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            firm_id=firm_id,
            session_id=session_id,
            auth_session_id=auth_session_id,
            kind=kind,
            payload=payload,
            status="OPEN",
        )
        self._db.add(row)
        self._db.flush()
        return row
