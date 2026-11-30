"""FastAPI application factory, middleware, and core health/capabilities endpoints."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from sqlalchemy import text

from app.container import build_container
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.tracing import clear_trace_context, set_trace_id
from app.modules.auth.api import router as auth_router
from app.modules.catalogue.api import router as catalogue_router
from app.modules.exports.api import router as exports_router
from app.modules.intelligence.api import router as intelligence_router
from app.modules.ledger.api import router as ledger_router
from app.modules.observability.api import router as debug_router
from app.modules.queries.api import router as queries_router
from app.modules.sessions.api import router as sessions_router
from app.modules.speech.api import router as speech_router
from app.modules.sync.api import router as sync_router

log = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    configure_logging(cfg.LOG_LEVEL, cfg.LOG_FORMAT)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        container = build_container(cfg)
        application.state.container = container
        log.info("app.started", app_env=cfg.APP_ENV, version=cfg.APP_VERSION)
        yield
        container.engine.dispose()
        log.info("app.stopped")

    application = FastAPI(
        title="LedgerFlow API",
        version=cfg.APP_VERSION,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def _trace_and_db_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming = request.headers.get("X-Request-ID", "").strip()
        trace_id = incoming or str(uuid.uuid4())
        set_trace_id(trace_id)
        db = request.app.state.container.session_factory()
        request.state.db = db
        try:
            response = await call_next(request)
            response.headers["X-Trace-Id"] = trace_id
            return response
        finally:
            db.close()
            clear_trace_context()

    register_exception_handlers(application)
    application.include_router(auth_router)
    application.include_router(catalogue_router)
    application.include_router(sessions_router)
    application.include_router(ledger_router)
    application.include_router(debug_router)
    application.include_router(intelligence_router)
    application.include_router(queries_router)
    application.include_router(speech_router)
    application.include_router(sync_router)
    application.include_router(exports_router)

    @application.get("/api/v1/health")
    def health(request: Request) -> dict[str, str]:
        """Liveness and database readiness check."""
        db_status = "ok"
        try:
            request.state.db.execute(text("SELECT 1"))
        except Exception:
            db_status = "error"
        return {"status": "ok" if db_status == "ok" else "degraded", "db": db_status}

    @application.get("/api/v1/capabilities")
    def capabilities() -> dict[str, object]:
        """Expose runtime feature availability without revealing secrets."""
        llm_configured = cfg.LLM_RUNTIME == "fake" or (
            cfg.LLM_RUNTIME != "disabled"
            and bool(cfg.LLM_INTENT_MODEL.strip() or cfg.LLM_LOCAL_MODEL.strip())
            and (
                bool(cfg.LLM_LOCAL_MODEL.strip())
                or not cfg.LLM_INTENT_MODEL.startswith("groq:")
                or bool(cfg.GROQ_API_KEY.get_secret_value().strip())
            )
        )
        groq_stt_configured = bool(
            cfg.GROQ_API_KEY.get_secret_value().strip() and cfg.GROQ_STT_MODEL.strip()
        )
        return {
            "app_env": cfg.APP_ENV,
            "version": cfg.APP_VERSION,
            "llm": {
                "configured": llm_configured,
                "intent_model": cfg.LLM_INTENT_MODEL or None,
                "local_model": cfg.LLM_LOCAL_MODEL or None,
                "sql_agent": cfg.SQL_AGENT_ENABLED and llm_configured,
            },
            "speech": [
                {
                    "id": "wispr_dictation",
                    "label": "Wispr Flow",
                    "mode": "text_field",
                    "available": True,
                    "reason": None,
                    "gives_confidence": False,
                    "realtime": True,
                },
                {
                    "id": "groq_stt",
                    "label": "Groq Whisper",
                    "mode": "audio_capture",
                    "available": groq_stt_configured,
                    "reason": None if groq_stt_configured else "Groq API key or model not set",
                    "gives_confidence": False,
                    "realtime": False,
                },
            ],
            "features": {
                "offline": True,
                "exports_pdf": True,
                "debug": cfg.DEBUG_ENDPOINTS_ENABLED,
            },
        }

    return application


app = create_app()
