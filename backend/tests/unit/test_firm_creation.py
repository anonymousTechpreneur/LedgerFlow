from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.crypto import FieldCipher
from app.core.errors import DomainError
from app.db.base import Base
from app.db.models import Business, ClarificationRow, Firm
from app.domain.clarifications import Clarification, ClarificationKind, Option
from app.modules.auth.schemas import Principal
from app.modules.catalogue.match_index import MatchIndexCache
from app.modules.catalogue.service import CatalogueService
from app.modules.intelligence.pipeline import UtterancePipeline
from app.modules.sessions.repository import SessionRepository
from app.modules.sessions.service import SessionService


@pytest.mark.asyncio
async def test_firm_creation_validates_code_and_requires_confirmation() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, auth = uuid4(), uuid4(), uuid4()
    with Session(engine) as db:
        db.add(Business(id=business, name="Test"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Main", short_code="MAIN", aliases=[]))
        db.commit()
        clock = Clock()
        settings = Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        sessions = SessionService(db, settings, clock, catalogue)
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), MagicMock()
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test"
        )
        question = Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="Firm name?",
            expects="TEXT",
            resume={"type": "CREATE_FIRM_NAME"},
        )
        row = SessionRepository(db).create_clarification(
            business,
            firm,
            None,
            auth,
            question.kind.value,
            question.model_dump(mode="json"),
            clock.now_utc(),
        )
        db.commit()
        name_result = await pipeline.answer_clarification(row.id, principal, value_text="New Firm")
        assert name_result.clarification is not None
        code_id = name_result.clarification.id
        with pytest.raises(DomainError, match="letters"):
            await pipeline.answer_clarification(code_id, principal, value_text="bad code")
        with pytest.raises(DomainError, match="already in use"):
            await pipeline.answer_clarification(code_id, principal, value_text="MAIN")
        code_result = await pipeline.answer_clarification(code_id, principal, value_text="new-1")
        assert code_result.clarification is not None
        assert (
            db.scalar(select(func.count()).select_from(Firm).where(Firm.business_id == business))
            == 1
        )
        confirm_id = code_result.clarification.id
        result = await pipeline.answer_clarification(confirm_id, principal, option_key="yes")
        assert result.navigation is not None and result.navigation.firm_id is not None
        created = db.get(Firm, result.navigation.firm_id)
        assert created is not None and (created.name, created.short_code) == ("New Firm", "NEW-1")
        repeated = await pipeline.answer_clarification(confirm_id, principal, option_key="yes")
        assert repeated.outcome == "FAILED"
        assert (
            db.scalar(select(func.count()).select_from(Firm).where(Firm.business_id == business))
            == 2
        )
        confirmation = Clarification(
            kind=ClarificationKind.CONFIRM_ACTION,
            question="Create another firm?",
            options=[Option(key="yes", label="Yes"), Option(key="no", label="No")],
            resume={"type": "CREATE_FIRM_CONFIRM", "name": "Other", "code": "NEW-1"},
        )
        another = SessionRepository(db).create_clarification(
            business,
            firm,
            None,
            auth,
            confirmation.kind.value,
            confirmation.model_dump(mode="json"),
            clock.now_utc(),
        )
        db.commit()
        another_id = another.id
        if engine.dialect.name == "postgresql":
            with pytest.raises(DomainError, match="already in use"):
                await pipeline.answer_clarification(another_id, principal, option_key="yes")
            still_open = db.get(ClarificationRow, another_id)
            assert still_open is not None and still_open.status == "OPEN"
        cancelled = await pipeline.answer_clarification(another_id, principal, option_key="no")
        assert cancelled.outcome == "IGNORED"
        assert (
            db.scalar(select(func.count()).select_from(Firm).where(Firm.business_id == business))
            == 2
        )
