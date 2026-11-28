"""Double-submit CSRF cookie and header verification."""

from __future__ import annotations

import hmac

from fastapi import Request

from app.core.errors import AuthError

SESSION_COOKIE_NAME = "lf_session"
CSRF_COOKIE_NAME = "lf_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"


def verify_csrf(request: Request) -> None:
    """Verify double-submit CSRF token on state-changing requests."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    cookie_tok = request.cookies.get(CSRF_COOKIE_NAME, "")
    header_tok = request.headers.get(CSRF_HEADER_NAME, "")
    if not cookie_tok or not header_tok or not hmac.compare_digest(cookie_tok, header_tok):
        raise AuthError("CSRF validation failed.", http_status=403, code="CSRF_FAILED")
