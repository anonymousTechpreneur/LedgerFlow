"""Composition root for LedgerFlow.

All external adapters and service factories are instantiated here from Settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import Clock
from app.core.config import Settings
from app.core.crypto import FieldCipher
from app.core.secrets import InternalSecrets, load_or_generate_secrets
from app.db.engine import create_db_engine, create_session_factory
from app.modules.auth.rate_limit import SlidingWindowRateLimiter
from app.modules.catalogue.match_index import MatchIndexCache
from app.modules.intelligence.ports import AgentRuntime
from app.modules.observability.run_recorder import LlmCallRecorder


@dataclass
class Container:
    """Application dependency container attached to app.state.container."""

    settings: Settings
    secrets: InternalSecrets
    cipher: FieldCipher
    clock: Clock
    engine: Engine
    session_factory: sessionmaker[Session]
    rate_limiter: SlidingWindowRateLimiter
    match_cache: MatchIndexCache
    # Intelligence runtime factory (Session -> AgentRuntime)
    runtime_factory: Callable[[Session], AgentRuntime] = field(default=lambda _db: _make_disabled())  # type: ignore[assignment]
    # Query service factory (Session -> service with run_template / run_freeform)
    query_service_factory: Callable[[Session], Any] | None = None


def _make_disabled() -> AgentRuntime:
    """Return a DisabledRuntime instance (import deferred to avoid cycle)."""
    from app.modules.intelligence.runtime.disabled_runtime import DisabledRuntime
    return DisabledRuntime()


def build_container(settings: Settings) -> Container:
    """Build the application dependency container from Settings."""
    secrets = load_or_generate_secrets(settings.DATA_DIR)
    cipher = FieldCipher(secrets.field_encryption_key)
    clock = Clock(settings.APP_TIMEZONE)
    engine = create_db_engine(settings.DATABASE_URL)
    session_factory = create_session_factory(engine)

    # ------------------------------------------------------------------ #
    # Build runtime factory based on LLM_RUNTIME setting
    # ------------------------------------------------------------------ #
    runtime_mode = settings.LLM_RUNTIME
    if runtime_mode == "disabled":
        def runtime_factory(_db: Session) -> AgentRuntime:
            from app.modules.intelligence.runtime.disabled_runtime import DisabledRuntime
            return DisabledRuntime()
    elif runtime_mode == "fake":
        def runtime_factory(_db: Session) -> AgentRuntime:  # type: ignore[misc]
            from app.modules.intelligence.runtime.fake_runtime import FakeRuntime
            return FakeRuntime(settings)
    elif runtime_mode in ("pydantic_ai", "auto"):
        intent_model = settings.LLM_INTENT_MODEL.strip()
        if not intent_model:
            # No model configured → disabled
            def runtime_factory(_db: Session) -> AgentRuntime:  # type: ignore[misc]
                from app.modules.intelligence.runtime.disabled_runtime import DisabledRuntime
                return DisabledRuntime()
        else:
            def runtime_factory(_db: Session) -> AgentRuntime:  # type: ignore[misc]
                from app.modules.intelligence.runtime.pydantic_ai_runtime import PydanticAIRuntime
                return PydanticAIRuntime(settings, LlmCallRecorder(_db))
    else:
        def runtime_factory(_db: Session) -> AgentRuntime:  # type: ignore[misc]
            from app.modules.intelligence.runtime.disabled_runtime import DisabledRuntime
            return DisabledRuntime()

    # ------------------------------------------------------------------ #
    # Build query service factory
    # ------------------------------------------------------------------ #
    def query_service_factory(db: Session) -> Any:
        from app.modules.queries.sql_agent import SqlAgentService
        from app.modules.queries.template_service import TemplateQueryService

        template_svc = TemplateQueryService(db, settings)
        if settings.SQL_AGENT_ENABLED:
            runtime = runtime_factory(db)
            sql_svc = SqlAgentService(db, runtime, settings)

            class _CombinedQueryService:
                """Combined service: template + optional freeform SQL."""

                def run_template(
                    self, business_id: Any, firm_id: Any, template: str, params: dict[str, Any]
                ) -> dict[str, Any]:
                    return template_svc.run_template(business_id, firm_id, template, params)

                async def run_freeform(
                    self, business_id: Any, firm_id: Any, question: str, run_id: Any = None
                ) -> dict[str, Any]:
                    return await sql_svc.run_freeform(business_id, firm_id, question, run_id)

            return _CombinedQueryService()
        return template_svc

    return Container(
        settings=settings,
        secrets=secrets,
        cipher=cipher,
        clock=clock,
        engine=engine,
        session_factory=session_factory,
        rate_limiter=SlidingWindowRateLimiter(window_seconds=60),
        match_cache=MatchIndexCache(),
        runtime_factory=runtime_factory,
        query_service_factory=query_service_factory,
    )
