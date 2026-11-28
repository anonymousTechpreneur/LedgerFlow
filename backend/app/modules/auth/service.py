"""Auth service: setup, login, logout, session lookup, and device revocation."""

from __future__ import annotations

import secrets
from datetime import timedelta
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.crypto import hash_token, sign_csrf
from app.core.errors import AuthError, NotFoundError
from app.modules.auth.rate_limit import SlidingWindowRateLimiter
from app.modules.auth.repository import AuthRepository
from app.modules.auth.schemas import (
    BusinessView,
    DeviceView,
    LoginRequest,
    MeView,
    Principal,
    SetupRequest,
    UserView,
)

_ph = PasswordHasher()


class AuthService:
    """Authentication and multi-device session management."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        clock: Clock,
        secret_key: str,
        rate_limiter: SlidingWindowRateLimiter,
    ) -> None:
        self._db = db
        self._repo = AuthRepository(db)
        self._settings = settings
        self._clock = clock
        self._secret_key = secret_key
        self._limiter = rate_limiter

    def setup_owner(
        self, req: SetupRequest, user_agent: str | None
    ) -> tuple[MeView, str, str]:
        """Create first business and owner if allowed and no users exist."""
        if not self._settings.ALLOW_SETUP or self._repo.any_user_exists():
            raise AuthError("Setup is disabled.", http_status=403, code="SETUP_DISABLED")

        biz, user = self._repo.create_business_and_owner(
            req.business_name, req.username, _ph.hash(req.password)
        )
        raw_token, csrf_token = self._issue_session(user.id, "Initial setup", user_agent)
        self._db.commit()
        me = MeView(
            user=UserView(id=user.id, username=user.username, role=user.role),
            business=BusinessView(id=biz.id, name=biz.name),
            demo_mode=self._settings.SEED_DEMO,
        )
        return me, raw_token, csrf_token

    def login(
        self, req: LoginRequest, client_ip: str, user_agent: str | None
    ) -> tuple[MeView, str, str]:
        """Authenticate owner and issue a new device session."""
        limit = self._settings.RATE_LIMIT_LOGIN_PER_MIN
        self._limiter.check(f"login:{client_ip}:{req.username}", limit)

        user = self._repo.get_user_by_username(req.username)
        if user is None:
            raise AuthError("Invalid username or password.")

        try:
            _ph.verify(user.password_hash, req.password)
        except VerifyMismatchError as exc:
            raise AuthError("Invalid username or password.") from exc

        biz = self._repo.get_business_by_id(user.business_id)
        if biz is None:
            raise AuthError("Business not found.")

        raw_token, csrf_token = self._issue_session(user.id, req.device_label, user_agent)
        self._db.commit()
        me = MeView(
            user=UserView(id=user.id, username=user.username, role=user.role),
            business=BusinessView(id=biz.id, name=biz.name),
            demo_mode=self._settings.SEED_DEMO,
        )
        return me, raw_token, csrf_token

    def authenticate(self, raw_token: str | None) -> tuple[Principal, MeView]:
        """Validate session cookie token and return Principal + MeView."""
        if not raw_token:
            raise AuthError("Authentication required.")
        now = self._clock.now_utc()
        found = self._repo.get_active_session_by_hash(hash_token(raw_token), now)
        if found is None:
            raise AuthError("Session expired or invalid.")
        sess, user, biz = found
        sess.last_seen_at = now
        self._db.commit()
        principal = Principal(
            user_id=user.id,
            business_id=biz.id,
            auth_session_id=sess.id,
            username=user.username,
            role=user.role,
        )
        me = MeView(
            user=UserView(id=user.id, username=user.username, role=user.role),
            business=BusinessView(id=biz.id, name=biz.name),
            demo_mode=self._settings.SEED_DEMO,
        )
        return principal, me

    def logout(self, principal: Principal) -> None:
        """Revoke the current device session."""
        self._repo.revoke_session(principal.auth_session_id, principal.user_id, self._clock.now_utc())
        self._db.commit()

    def list_devices(self, principal: Principal) -> list[DeviceView]:
        """List all active login devices for the current owner."""
        sessions = self._repo.list_active_sessions(principal.user_id, self._clock.now_utc())
        return [
            DeviceView(
                id=s.id,
                device_label=s.device_label,
                user_agent=s.user_agent,
                last_seen_at=s.last_seen_at,
                expires_at=s.expires_at,
                current=(s.id == principal.auth_session_id),
            )
            for s in sessions
        ]

    def revoke_device(self, principal: Principal, device_id: UUID) -> None:
        """Revoke another (or current) device session."""
        ok = self._repo.revoke_session(device_id, principal.user_id, self._clock.now_utc())
        if not ok:
            raise NotFoundError("Device session not found.")
        self._db.commit()

    def _issue_session(
        self, user_id: UUID, device_label: str | None, user_agent: str | None
    ) -> tuple[str, str]:
        raw_token = secrets.token_urlsafe(32)
        t_hash = hash_token(raw_token)
        now = self._clock.now_utc()
        expires_at = now + timedelta(hours=self._settings.AUTH_SESSION_TTL_HOURS)
        self._repo.create_session(user_id, t_hash, device_label, user_agent, now, expires_at)
        csrf_token = sign_csrf(t_hash, self._secret_key)
        return raw_token, csrf_token
