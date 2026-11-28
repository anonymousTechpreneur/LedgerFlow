"""FastAPI routers and auth dependencies."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from app.modules.auth.csrf import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME, verify_csrf
from app.modules.auth.schemas import DeviceView, LoginRequest, MeView, Principal, SetupRequest
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def get_auth_service(request: Request) -> AuthService:
    """Resolve AuthService from app container + request DB session."""
    container = request.app.state.container
    db = request.state.db
    return AuthService(
        db=db,
        settings=container.settings,
        clock=container.clock,
        secret_key=container.secrets.app_secret_key,
        rate_limiter=container.rate_limiter,
    )


def get_current_principal(
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> Principal:
    """Authenticate request via session cookie and enforce CSRF on mutations."""
    raw_token = request.cookies.get(SESSION_COOKIE_NAME)
    principal, _ = svc.authenticate(raw_token)
    verify_csrf(request)
    return principal


def _set_auth_cookies(response: Response, raw_token: str, csrf_token: str, secure: bool) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=secure,
        path="/",
    )


@router.post("/setup", response_model=MeView)
def setup_owner(
    body: SetupRequest,
    request: Request,
    response: Response,
    svc: AuthService = Depends(get_auth_service),
) -> MeView:
    """First-run owner and business setup."""
    me, raw_token, csrf_token = svc.setup_owner(body, request.headers.get("user-agent"))
    _set_auth_cookies(
        response, raw_token, csrf_token, request.app.state.container.settings.COOKIE_SECURE
    )
    return me


@router.post("/login", response_model=MeView)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    svc: AuthService = Depends(get_auth_service),
) -> MeView:
    """Authenticate owner and set session + CSRF cookies."""
    client_ip = request.client.host if request.client else "unknown"
    me, raw_token, csrf_token = svc.login(body, client_ip, request.headers.get("user-agent"))
    _set_auth_cookies(
        response, raw_token, csrf_token, request.app.state.container.settings.COOKIE_SECURE
    )
    return me


@router.post("/logout", status_code=204)
def logout(
    response: Response,
    principal: Principal = Depends(get_current_principal),
    svc: AuthService = Depends(get_auth_service),
) -> None:
    """Revoke current device session and clear cookies."""
    svc.logout(principal)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


@router.get("/me", response_model=MeView)
def get_me(
    request: Request,
    svc: AuthService = Depends(get_auth_service),
) -> MeView:
    """Return current authenticated owner and business."""
    _, me = svc.authenticate(request.cookies.get(SESSION_COOKIE_NAME))
    return me


@router.get("/devices", response_model=list[DeviceView])
def list_devices(
    principal: Principal = Depends(get_current_principal),
    svc: AuthService = Depends(get_auth_service),
) -> list[DeviceView]:
    """List active login devices for the current owner."""
    return svc.list_devices(principal)


@router.delete("/devices/{device_id}", status_code=204)
def revoke_device(
    device_id: UUID,
    principal: Principal = Depends(get_current_principal),
    svc: AuthService = Depends(get_auth_service),
) -> None:
    """Revoke a specific device session."""
    svc.revoke_device(principal, device_id)
