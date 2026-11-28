"""Auth repository for users, businesses, and server-side login sessions."""

from __future__ import annotations

import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AppUser, AuthSession, Business


class AuthRepository:
    """Database access for auth entities."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def any_user_exists(self) -> bool:
        """Return True if at least one user exists."""
        return self._db.scalar(select(AppUser.id).limit(1)) is not None

    def get_user_by_username(self, username: str) -> AppUser | None:
        """Find an owner account by username."""
        return self._db.scalar(select(AppUser).where(AppUser.username == username))

    def get_user_by_id(self, user_id: UUID) -> AppUser | None:
        """Fetch an owner account by id."""
        return self._db.get(AppUser, user_id)

    def get_business_by_id(self, business_id: UUID) -> Business | None:
        """Fetch a business by id."""
        return self._db.get(Business, business_id)

    def create_business_and_owner(
        self, business_name: str, username: str, password_hash: str
    ) -> tuple[Business, AppUser]:
        """Create a new business and its initial OWNER user."""
        biz = Business(id=uuid.uuid4(), name=business_name)
        self._db.add(biz)
        self._db.flush()
        user = AppUser(
            id=uuid.uuid4(),
            business_id=biz.id,
            username=username,
            password_hash=password_hash,
            role="OWNER",
        )
        self._db.add(user)
        self._db.flush()
        return biz, user

    def create_session(
        self,
        user_id: UUID,
        token_hash: str,
        device_label: str | None,
        user_agent: str | None,
        now: datetime,
        expires_at: datetime,
    ) -> AuthSession:
        """Insert a new server-side login session."""
        sess = AuthSession(
            id=uuid.uuid4(),
            user_id=user_id,
            token_hash=token_hash,
            device_label=device_label,
            user_agent=user_agent,
            last_seen_at=now,
            expires_at=expires_at,
        )
        self._db.add(sess)
        self._db.flush()
        return sess

    def get_active_session_by_hash(
        self, token_hash: str, now: datetime
    ) -> tuple[AuthSession, AppUser, Business] | None:
        """Return active (unrevoked, unexpired) session with user and business."""
        row = self._db.execute(
            select(AuthSession, AppUser, Business)
            .join(AppUser, AuthSession.user_id == AppUser.id)
            .join(Business, AppUser.business_id == Business.id)
            .where(
                AuthSession.token_hash == token_hash,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        ).first()
        if row is None:
            return None
        return row[0], row[1], row[2]

    def list_active_sessions(self, user_id: UUID, now: datetime) -> list[AuthSession]:
        """List all non-revoked, non-expired sessions for a user."""
        return list(
            self._db.scalars(
                select(AuthSession)
                .where(
                    AuthSession.user_id == user_id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > now,
                )
                .order_by(AuthSession.last_seen_at.desc())
            ).all()
        )

    def revoke_session(self, session_id: UUID, user_id: UUID, now: datetime) -> bool:
        """Revoke a specific device session owned by user_id."""
        sess = self._db.scalar(
            select(AuthSession).where(
                AuthSession.id == session_id,
                AuthSession.user_id == user_id,
            )
        )
        if sess is None:
            return False
        sess.revoked_at = now
        self._db.flush()
        return True
