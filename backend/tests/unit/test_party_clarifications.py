from unittest.mock import MagicMock
from uuid import UUID

import pytest

from app.core.config import Settings
from app.core.errors import DomainError
from app.domain.clarifications import Clarification, ClarificationKind, Option, from_issue
from app.domain.draft import Draft, MatchState, TxnKind
from app.domain.issues import Issue, IssueCode, Severity
from app.domain.matching import MatchCandidate
from app.modules.auth.schemas import Principal
from app.modules.intelligence.pipeline import UtterancePipeline
from app.modules.intelligence.schemas import Mention
from app.modules.intelligence.translator import _resolve_entity


def test_similar_but_different_party_name_requires_confirmation() -> None:
    candidates = (MatchCandidate(UUID(int=1), "Shubham", ("Shubham",)),)
    slot = _resolve_entity(
        Mention(mention="Shubham Kumar"), candidates, {}, Settings(_env_file=None)
    )
    assert slot.state != MatchState.VERIFIED


def test_known_exact_party_name_remains_verified() -> None:
    candidates = (MatchCandidate(UUID(int=1), "Shubham", ("Shubham",)),)
    slot = _resolve_entity(Mention(mention="Shubham"), candidates, {}, Settings(_env_file=None))
    assert slot.id == UUID(int=1)
    assert slot.state == MatchState.VERIFIED


def test_known_exact_alias_remains_verified() -> None:
    candidates = (MatchCandidate(UUID(int=1), "Shubham Kumar", ("Shubham Kumar", "SK Traders")),)
    slot = _resolve_entity(Mention(mention="SK Traders"), candidates, {}, Settings(_env_file=None))
    assert slot.id == UUID(int=1)
    assert slot.state == MatchState.VERIFIED


def test_ambiguous_party_offers_creating_a_new_party() -> None:
    issue = Issue(
        code=IssueCode.PARTY_AMBIGUOUS,
        severity=Severity.BLOCKING,
        path="party",
        message="Multiple matches",
        data={"options": [str(UUID(int=1))], "mention": "Shubham"},
    )
    clarification = from_issue(issue, Draft(kind=TxnKind.SALE, firm_id=UUID(int=2)), str)
    assert any(option.key == "new" for option in clarification.options)


def test_ambiguous_product_offers_creating_a_new_product() -> None:
    issue = Issue(
        code=IssueCode.PRODUCT_AMBIGUOUS,
        severity=Severity.BLOCKING,
        path="lines.L1.product",
        message="Multiple matches",
        data={"options": [str(UUID(int=1))], "mention": "Chana dal"},
    )
    clarification = from_issue(issue, Draft(kind=TxnKind.SALE, firm_id=UUID(int=2)), str)
    assert any(option.key == "new" for option in clarification.options)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [{"option_key": "CUSTOMER"}, {"value_text": "ग्राहक"}])
async def test_stale_party_creation_does_not_create_party(answer: dict[str, str]) -> None:
    pipeline = object.__new__(UtterancePipeline)
    pipeline._session_repo = MagicMock()
    pipeline._catalogue = MagicMock()
    clarification = Clarification(
        kind=ClarificationKind.CHOOSE_ONE,
        question='Create "Shubham" as:',
        options=[Option(key="CUSTOMER", label="Customer", value="CUSTOMER")],
        resume={
            "type": "CREATE_PARTY_KIND",
            "session_id": str(UUID(int=3)),
            "session_version": 1,
            "name": "Shubham",
        },
    )
    row = MagicMock(
        status="OPEN",
        session_id=UUID(int=3),
        firm_id=UUID(int=4),
        payload=clarification.model_dump(mode="json"),
    )
    pipeline._session_repo.get_clarification.return_value = row
    pipeline._session_repo.get_session.return_value = MagicMock(firm_id=UUID(int=4), version=2)
    principal = Principal(
        user_id=UUID(int=1),
        business_id=UUID(int=2),
        auth_session_id=UUID(int=5),
        username="test",
    )
    with pytest.raises(DomainError, match="draft changed"):
        await pipeline.answer_clarification(UUID(int=6), principal, **answer)
    pipeline._catalogue.create_party.assert_not_called()


@pytest.mark.asyncio
async def test_product_navigation_checks_that_selected_product_is_still_active() -> None:
    pipeline = object.__new__(UtterancePipeline)
    pipeline._session_repo = MagicMock()
    pipeline._catalogue = MagicMock()
    pipeline._clock = MagicMock()
    pipeline._db = MagicMock()
    product_id = UUID(int=7)
    clarification = Clarification(
        kind=ClarificationKind.CHOOSE_ONE,
        question="Which product?",
        options=[Option(key="1", label="Rice", value=str(product_id))],
        resume={"type": "NAVIGATE_PRODUCT"},
    )
    row = MagicMock(
        status="OPEN", session_id=None, auth_session_id=UUID(int=5),
        payload=clarification.model_dump(mode="json"),
    )
    pipeline._session_repo.get_clarification.return_value = row
    principal = Principal(
        user_id=UUID(int=1), business_id=UUID(int=2),
        auth_session_id=UUID(int=5), username="test",
    )
    pipeline._catalogue.load_product_infos.return_value = {}
    with pytest.raises(DomainError, match="no longer exists"):
        await pipeline.answer_clarification(UUID(int=6), principal, option_key="1")
    pipeline._db.commit.assert_not_called()
    pipeline._catalogue.load_product_infos.return_value = {product_id: object()}
    result = await pipeline.answer_clarification(UUID(int=6), principal, option_key="1")
    assert result.navigation is not None
    assert result.navigation.product_id == product_id
    assert result.navigation.destination == "INVENTORY"
