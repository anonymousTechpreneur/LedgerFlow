from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.crypto import FieldCipher
from app.core.errors import DomainError
from app.db.base import Base
from app.db.models import (
    Business, DraftSession, Firm, Party, Product, Transaction, TransactionLine, Utterance,
)
from app.domain.clarifications import Clarification, Option
from app.domain.draft import (
    AddLine, Draft, EntitySlot, MatchState, PaymentMode, PaymentPart, SetPayments, TxnKind, UpdateLine,
)
from app.domain.session_states import SessionEvent
from app.modules.auth.schemas import Principal
from app.modules.catalogue.match_index import MatchIndexCache
from app.modules.catalogue.schemas import ProductCreate
from app.modules.catalogue.service import CatalogueService
from app.modules.intelligence.clarification_interpreter import interpret_clarification
from app.modules.intelligence.draft_edit_interpreter import interpret_draft_edit
from app.modules.intelligence.fast_path import try_fast_path
from app.modules.intelligence.pipeline import UtterancePipeline, UtteranceRequest
from app.modules.intelligence.schemas import (
    AnswerClarification, ClarificationInterpretation, DraftEditInterpretation, EditLine,
    IntentEnvelope, Value,
)
from app.modules.sessions.schemas import SessionView
from app.modules.sessions.service import SessionService


@pytest.mark.parametrize(
    ("text", "options", "expected"),
    [
        ("cash m liye", [Option(key="CASH", label="Cash", value="CASH")], "CASH"),
        ("basmati rice", [Option(key="1", label="Basmati Rice (Rice)", value="product")], "1"),
        ("basmati rice", [
            Option(key="1", label="Basmati Rice (Rice)", value="first"),
            Option(key="2", label="Rice", value="second"),
        ], None),
        ("not cash use digital", [
            Option(key="CASH", label="Cash", value="CASH"),
            Option(key="DIGITAL", label="Digital / UPI", value="DIGITAL"),
        ], None),
    ],
)
def test_choice_matching_uses_unique_spoken_labels_and_respects_negation(text, options, expected):
    question = Clarification(kind="CHOOSE_ONE", question="Choose", options=options, resume={})
    result = try_fast_path(text, False, True, question)
    assert (result.actions[0].option_key if result else None) == expected


@pytest.fixture
def conversational_draft():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as db:
        business, firm, party, auth = (uuid4() for _ in range(4))
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        product = catalogue.create_product(
            business, ProductCreate(name="Rice", dimension="MASS", display_unit="kg"),
        )
        sessions = SessionService(db, settings, clock, catalogue)
        runtime = MagicMock()
        runtime.is_configured.return_value = False
        pipeline = UtterancePipeline(db, settings, clock, catalogue, sessions, MagicMock(), runtime)
        principal = Principal(user_id=uuid4(), business_id=business, auth_session_id=auth, username="test")
        yield db, business, firm, party, product, sessions, pipeline, principal, runtime


@pytest.mark.asyncio
async def test_item_unit_and_rate_answers_unstick_draft_without_model(conversational_draft):
    db, business, firm, party, product, sessions, pipeline, principal, runtime = conversational_draft
    draft = sessions.create_session(
        business, firm, TxnKind.PURCHASE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="10")],
    )
    _, question = pipeline._next_clarification(principal, draft)
    db.commit()
    result = await pipeline.answer_clarification(question.id, principal, value_text="10 kg")
    assert result.active_session.lines[0].unit == "kg"
    assert result.clarification.expects == "RATE"
    result = await pipeline.answer_clarification(result.clarification.id, principal, value_text="250 rupees")
    assert result.active_session.lines[0].rate_paise == 25000
    assert result.active_session.total_paise == 250000
    runtime.run.assert_not_called()


@pytest.mark.asyncio
async def test_conversational_clarification_values_and_choice_are_grounded(conversational_draft):
    db, business, firm, party, product, sessions, pipeline, principal, runtime = conversational_draft
    runtime.is_configured.return_value = True
    runtime.run = AsyncMock(side_effect=[
        MagicMock(output=ClarificationInterpretation(unit="kg")),
        MagicMock(output=ClarificationInterpretation(
            value=Decimal("175"), value_source="175", unit="rupees per kilo",
        )),
    ])
    draft = sessions.create_session(
        business, firm, TxnKind.PURCHASE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="10")],
    )
    _, question = pipeline._next_clarification(principal, draft)
    db.commit()
    result = await pipeline.answer_clarification(question.id, principal, value_text="measure it in kilos please")
    assert result.llm_used and result.active_session.lines[0].unit == "kg"
    result = await pipeline.answer_clarification(
        result.clarification.id, principal, value_text="the rate is 175 rupees per kilo",
    )
    assert result.llm_used and result.active_session.lines[0].rate_paise == 17500
    result = await pipeline.answer_clarification(
        result.clarification.id, principal, value_text="please pay using phonepe",
    )
    assert result.active_session.payments[0].mode == PaymentMode.DIGITAL
    assert result.active_session.total_paise == 175000


@pytest.mark.asyncio
async def test_model_cannot_invent_clarification_value(conversational_draft):
    db, business, firm, party, product, sessions, pipeline, principal, runtime = conversational_draft
    runtime.is_configured.return_value = True
    runtime.run = AsyncMock(return_value=MagicMock(output=ClarificationInterpretation(
        value=Decimal("250"), value_source="250",
    )))
    draft = sessions.create_session(
        business, firm, TxnKind.SALE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="2", unit="kg")],
    )
    _, question = pipeline._next_clarification(principal, draft)
    db.commit()
    result = await pipeline.answer_clarification(question.id, principal, value_text="the rate is 200 rupees")
    assert result.outcome == "NOT_UNDERSTOOD"
    assert sessions.get_session(business, draft.id).lines[0].rate_paise is None
    assert sessions.get_session(business, draft.id).open_clarification.id == question.id


@pytest.mark.asyncio
async def test_hindi_units_are_normalized_and_ambiguous_totals_are_rejected():
    settings = Settings(_env_file=None)
    runtime = MagicMock()
    runtime.run = AsyncMock(side_effect=[
        MagicMock(output=ClarificationInterpretation(unit="किलो", text="इसे किलो में मापो")),
        MagicMock(output=ClarificationInterpretation(
            value=Decimal("200"), value_source="200", unit="rupees",
        )),
    ])
    question = Clarification(
        kind="PROVIDE_VALUE", question="What unit?", expects="TEXT",
        resume={"issue_code": "UNIT_MISSING"},
    )
    answer = await interpret_clarification(runtime, settings, uuid4(), question, "इसे किलो में मापो")
    assert answer.unit == "kg" and answer.text == "kg"
    rate = Clarification(kind="PROVIDE_VALUE", question="What rate?", expects="RATE", resume={})
    assert await interpret_clarification(
        runtime, settings, uuid4(), rate, "the total is 200 rupees",
    ) is None


@pytest.mark.asyncio
async def test_draft_chat_routes_model_followup_through_grounded_interpreter(conversational_draft):
    db, business, firm, party, product, sessions, pipeline, principal, runtime = conversational_draft
    runtime.is_configured.return_value = True
    runtime.run = AsyncMock(side_effect=[
        MagicMock(
            output=IntentEnvelope(actions=[AnswerClarification(text="made up")]),
            cost_estimate=Decimal("0"),
        ),
        MagicMock(output=ClarificationInterpretation(unit="kg")),
    ])
    draft = sessions.create_session(
        business, firm, TxnKind.SALE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="10")],
    )
    _, question = pipeline._next_clarification(principal, draft)
    assert question is not None
    db.commit()
    result = await pipeline.handle(
        UtteranceRequest(text="measure it in kilos please", active_session_id=draft.id,
                         client_request_id=str(uuid4())),
        principal, firm,
    )
    assert result.llm_used
    assert result.active_session.lines[0].unit == "kg"
    assert result.clarification.expects == "RATE"


@pytest.mark.asyncio
@pytest.mark.parametrize("from_question", [False, True])
async def test_invalid_general_intent_recovers_as_grounded_named_item_rate_edit(
    conversational_draft, from_question,
):
    db, business, firm, party, product, sessions, pipeline, principal, runtime = conversational_draft
    runtime.is_configured.return_value = True
    runtime.run = AsyncMock(side_effect=[
        MagicMock(output=IntentEnvelope(actions=[EditLine(
            line_ref="L1", field="quantity", to_value=Value(value=Decimal("2"), source_text="2"),
        )]), cost_estimate=Decimal("0")),
        MagicMock(output=DraftEditInterpretation(
            field="rate", field_source="rate", value=Decimal("2"), value_source="2",
        ), cost_estimate=Decimal("0")),
    ])
    draft = sessions.create_session(
        business, firm, TxnKind.PURCHASE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="10")],
    )
    _, question = pipeline._next_clarification(principal, draft)
    assert question is not None
    db.commit()
    if from_question:
        result = await pipeline.answer_clarification(
            question.id, principal, value_text="rate is 2 for rice",
        )
    else:
        result = await pipeline.handle(
            UtteranceRequest(text="rate is 2 for rice", active_session_id=draft.id,
                             client_request_id=str(uuid4())), principal, firm,
        )
    assert result.active_session.lines[0].rate_paise == 200
    assert result.active_session.lines[0].quantity == "10"
    assert result.clarification is not None
    assert result.clarification.question == "What is the unit?"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "field", "source", "value", "value_source"),
    [
        ("rate is 2 for rice", "quantity", "rate", "2", "2"),
        ("rate is 2 for rice", "rate", "rate", "3", "3"),
        ("rate is 2 per litre for rice", "rate", "rate", "2", "2"),
        ("not 2 for rice", "rate", "rate", "2", "2"),
        ("rice from 2 to 3", "rate", "rate", "3", "3"),
        ("what are my sales for rice", "rate", "rate", "2", "2"),
    ],
)
async def test_draft_edit_recovery_rejects_unsafe_interpretations(
    conversational_draft, text, field, source, value, value_source,
):
    db, business, firm, party, product, sessions, pipeline, principal, runtime = conversational_draft
    runtime.run = AsyncMock(return_value=MagicMock(
        output=DraftEditInterpretation(
            field=field, field_source=source, value=Decimal(value), value_source=value_source,
        ), cost_estimate=Decimal("0"),
    ))
    draft = sessions.create_session(
        business, firm, TxnKind.PURCHASE, party_id=party,
        ops=[AddLine(
            product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="10", unit="kg",
        )],
    )
    recovered, _ = await interpret_draft_edit(
        runtime, pipeline._settings, business, uuid4(),
        Draft.model_validate(db.get(DraftSession, draft.id).draft),
        pipeline._catalogue.get_match_index(business), text,
    )
    assert recovered is None


def test_last_posted_same_firm_and_kind_price_is_default_and_editable(conversational_draft):
    db, business, firm, party, product, sessions, _, _, _ = conversational_draft
    now = datetime.now(timezone.utc)
    other_firm = uuid4()
    db.add(Firm(id=other_firm, business_id=business, name="Other", short_code="O", aliases=[]))
    sample = db.get(Product, product.id)
    sample.reference_sale_paise = 5000
    sample.reference_purchase_paise = 4000
    sample.reference_price_unit = "kg"
    sample.reference_price_source = "DEMO"
    for index, (txn_firm, kind, status, rate) in enumerate([
        (firm, "SALE", "POSTED", 10000),
        (firm, "PURCHASE", "POSTED", 7000),
        (other_firm, "SALE", "POSTED", 30000),
        (firm, "SALE", "POSTED", 12000),
        (firm, "SALE", "REVERSED", 40000),
    ]):
        txn = Transaction(
            id=uuid4(), business_id=business, firm_id=txn_firm, party_id=party, kind=kind,
            status=status, txn_no=str(index), total_paise=rate, idempotency_key=str(index),
            confirmed_at=now + timedelta(seconds=index),
        )
        db.add(txn)
        db.add(TransactionLine(
            transaction_id=txn.id, line_no=1, product_id=product.id, entered_qty=1,
            entered_unit="kg", qty_base=1000, rate_paise=rate, rate_unit="kg", amount_paise=rate,
        ))
    db.commit()
    draft = sessions.create_session(
        business, firm, TxnKind.SALE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="2", unit="kg")],
    )
    assert draft.lines[0].rate_paise == 12000
    assert draft.lines[0].rate_source == "last_sale"
    updated = sessions.apply_ops(business, draft.id, draft.version, [UpdateLine(line_id="L1", rate_paise=15000)])
    assert updated.lines[0].rate_paise == 15000
    assert updated.lines[0].rate_source is None
    purchase = sessions.create_session(
        business, firm, TxnKind.PURCHASE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="1", unit="kg")],
    )
    assert purchase.lines[0].rate_paise == 7000
    assert purchase.lines[0].rate_source == "last_purchase"
    sample_purchase = sessions.create_session(
        business, other_firm, TxnKind.PURCHASE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="1", unit="kg")],
    )
    assert sample_purchase.lines[0].rate_paise == 4000
    assert sample_purchase.lines[0].rate_source == "demo_reference"
    explicit = sessions.create_session(
        business, firm, TxnKind.SALE, party_id=party,
        ops=[AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN), quantity="1",
                     unit="kg", rate_paise=9000)],
    )
    assert explicit.lines[0].rate_paise == 9000
    assert explicit.lines[0].rate_source is None

    utterance = Utterance(
        id=uuid4(), business_id=business, firm_id=firm,
        text="add 2 kg rice at 99 rupees", speech_source="text", client_request_id=str(uuid4()),
    )
    db.add(utterance)
    db.flush()
    uncertain = sessions.create_session(
        business, firm, TxnKind.SALE, party_id=party, utterance_id=utterance.id,
        ops=[AddLine(product=EntitySlot(mention="rice"), quantity="2", unit="kg")],
    )
    selected = sessions.apply_ops(
        business, uncertain.id, uncertain.version,
        [UpdateLine(line_id="L1", product=EntitySlot(id=product.id, state=MatchState.CHOSEN))],
    )
    assert selected.lines[0].rate_paise is None
    assert any(issue["code"] == "UNGROUNDED_VALUE" for issue in selected.lines[0].issues)


@pytest.mark.asyncio
@pytest.mark.parametrize("via_question", [False, True])
@pytest.mark.parametrize(
    ("text", "expected_rate", "expected_payment", "expected_total"),
    [
        ("change badam rate to 6.50", 650, 50000, 1300),
        ("change rate of badam to 7", 700, 50000, 1400),
        ("change payment to 10 cash", 500, 1000, 1000),
    ],
)
async def test_correct_draft_rate_and_payment_without_llm(
    text: str, expected_rate: int, expected_payment: int, expected_total: int, via_question: bool,
) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, party, auth = (uuid4() for _ in range(4))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        product = catalogue.create_product(
            business, ProductCreate(name="Badam", dimension="MASS", display_unit="kg"),
        )
        sessions = SessionService(db, settings, clock, catalogue)
        runtime = MagicMock()
        runtime.is_configured.return_value = False
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), runtime,
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        draft = sessions.create_session(
            business, firm, TxnKind.SALE, party_id=party, auth_session_id=auth,
            ops=[
                AddLine(product=EntitySlot(id=product.id, mention="badam", state=MatchState.CHOSEN),
                        quantity="2", unit="kg", rate_paise=500),
                SetPayments(parts=[PaymentPart(mode=PaymentMode.CASH, amount_paise=50000)]),
            ],
        )
        _, question = pipeline._next_clarification(principal, draft)
        assert question is not None
        db.commit()
        if via_question:
            await pipeline.answer_clarification(question.id, principal, value_text=text)
        else:
            await pipeline.handle(
                UtteranceRequest(text=text, active_session_id=draft.id, client_request_id=str(uuid4())),
                principal, firm,
            )
        current = sessions.get_session(business, draft.id)
        assert current.lines[0].rate_paise == expected_rate
        assert current.payments[0].amount_paise == expected_payment
        assert current.total_paise == expected_total


@pytest.mark.asyncio
@pytest.mark.parametrize("via_question", [False, True])
@pytest.mark.parametrize(
    ("text", "expected_quantity"),
    [
        ("change 2kg badam to 100kg", "100"),
        ("change badam quantity to 100 kg", "100"),
        ("badam ki quantity 100 kilo kar do", "100"),
        ("change quantity to 3 kg for badam", "3"),
        ("change quantity to 3 for badam", "3"),
        ("change quantity to 3 g for badam", "2"),
        ("change quantity of badam to 100 g", "2"),
        ("change 2g badam to 100g", "2"),
        ("change 3kg badam to 100kg", "2"),
    ],
)
async def test_edit_quantity_during_overpayment_without_llm(
    text: str, expected_quantity: str, via_question: bool,
) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, party, auth = (uuid4() for _ in range(4))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        product = catalogue.create_product(
            business, ProductCreate(name="Badam", dimension="MASS", display_unit="kg"),
        )
        sessions = SessionService(db, settings, clock, catalogue)
        runtime = MagicMock()
        runtime.is_configured.return_value = False
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), runtime,
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        draft = sessions.create_session(
            business, firm, TxnKind.SALE, party_id=party, auth_session_id=auth,
            ops=[
                AddLine(product=EntitySlot(id=product.id, mention="badam", state=MatchState.CHOSEN),
                        quantity="2", unit="kg", rate_paise=500),
                SetPayments(parts=[PaymentPart(mode=PaymentMode.CASH, amount_paise=50000)]),
            ],
        )
        _, question = pipeline._next_clarification(principal, draft)
        assert question is not None
        db.commit()
        if via_question:
            result = await pipeline.answer_clarification(question.id, principal, value_text=text)
        else:
            result = await pipeline.handle(
                UtteranceRequest(text=text, active_session_id=draft.id, client_request_id=str(uuid4())),
                principal, firm,
            )
        current = sessions.get_session(business, draft.id)
        assert current.lines[0].quantity == expected_quantity
        assert current.total_paise == int(expected_quantity) * 500
        assert current.payments[0].amount_paise == 50000
        if expected_quantity == "100":
            assert result.outcome != "LLM_NOT_CONFIGURED"


@pytest.mark.asyncio
async def test_current_stock_query_during_draft_without_llm() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, party, auth = (uuid4() for _ in range(4))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        product = catalogue.create_product(
            business, ProductCreate(name="Badam", dimension="MASS", display_unit="kg"),
        )
        sessions = SessionService(db, settings, clock, catalogue)
        runtime = MagicMock()
        runtime.is_configured.return_value = False
        queries = MagicMock()
        answer = {"template": "STOCK_LEVEL", "rows": [{"product_name": "Badam"}], "total": 1}
        queries.run_template.return_value = answer
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), runtime, queries,
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        draft = sessions.create_session(
            business, firm, TxnKind.SALE, party_id=party, auth_session_id=auth,
            ops=[AddLine(
                product=EntitySlot(id=product.id, mention="badam", state=MatchState.CHOSEN),
                quantity="2", unit="kg", rate_paise=25000,
            ), SetPayments(parts=[PaymentPart(mode=PaymentMode.CASH, amount_paise=50000)])],
        )
        db.commit()
        result = await pipeline.handle(
            UtteranceRequest(text="current stock", active_session_id=draft.id,
                             client_request_id=str(uuid4())),
            principal, firm,
        )
        assert result.outcome == "QUERY_ANSWERED"
        assert result.answer == answer
        assert not result.llm_used
        assert sessions.get_session(business, draft.id).lines[0].quantity == "2"
        runtime.run.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_question", [False, True])
async def test_overpayment_can_be_explicitly_replaced_by_full_cash(
    legacy_question: bool,
) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, party, auth = (uuid4() for _ in range(4))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        product = catalogue.create_product(
            business, ProductCreate(name="Badam", dimension="MASS", display_unit="kg"),
        )
        sessions = SessionService(db, settings, clock, catalogue)
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), MagicMock(),
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        draft = sessions.create_session(
            business, firm, TxnKind.SALE, party_id=party, auth_session_id=auth,
            ops=[
                AddLine(product=EntitySlot(id=product.id, state=MatchState.CHOSEN),
                        quantity="2", unit="kg", rate_paise=500),
                SetPayments(parts=[PaymentPart(mode=PaymentMode.CASH, amount_paise=50000)]),
            ],
        )
        _, question = pipeline._next_clarification(principal, draft)
        assert question is not None
        assert any(option.key == "CASH" for option in question.options)
        if legacy_question:
            row = pipeline._session_repo.get_clarification(business, question.id)
            assert row is not None
            row.kind = "PROVIDE_VALUE"
            row.payload = {
                **row.payload, "kind": "PROVIDE_VALUE", "options": [], "expects": "TEXT",
            }
        db.commit()
        if legacy_question:
            recovered = await pipeline.answer_clarification(question.id, principal, value_text="cash")
            assert recovered.clarification is not None
            assert any(option.key == "CASH" for option in recovered.clarification.options)
            assert recovered.active_session is not None
            assert recovered.active_session.payments[0].amount_paise == 50000
            question = recovered.clarification
        result = await pipeline.answer_clarification(question.id, principal, option_key="CASH")
        assert result.active_session is not None
        assert result.active_session.total_paise == 1000
        assert result.active_session.payments[0].amount_paise == 1000
        assert all(issue.code != "PAYMENT_EXCEEDS_TOTAL" for issue in result.active_session.issues)


@pytest.mark.asyncio
async def test_clarifying_quantity_does_not_confirm_uncertain_rate() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, party, auth = (uuid4() for _ in range(4))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        product = catalogue.create_product(
            business, ProductCreate(name="Rice", dimension="MASS", display_unit="kg"),
        )
        sessions = SessionService(db, settings, clock, catalogue)
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), MagicMock(),
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        draft = sessions.create_session(
            business, firm, TxnKind.SALE, party_id=party, auth_session_id=auth,
            ops=[AddLine(
                product=EntitySlot(id=product.id, state=MatchState.CHOSEN),
                quantity="2", unit="kg", rate_paise=2000, ungrounded=["quantity", "rate"],
            )],
        )
        _, question = pipeline._next_clarification(principal, draft)
        assert question is not None
        assert "quantity" in question.question.lower()
        db.commit()
        result = await pipeline.answer_clarification(question.id, principal, value_text="5 kg")
        assert result.active_session is not None
        assert not result.active_session.ready
        assert result.clarification is not None
        assert "rate" in result.clarification.question.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("new sale", "SALE"),
        ("new purchase", "PURCHASE"),
        ("payment received", "RECEIPT"),
        ("payment made", "PAYMENT"),
    ],
)
async def test_start_transaction_without_llm(text: str, kind: str) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, auth = (uuid4() for _ in range(3))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        sessions = SessionService(db, settings, clock, catalogue)
        runtime = MagicMock()
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), runtime,
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        result = await pipeline.handle(
            UtteranceRequest(text=text, client_request_id=str(uuid4())), principal, firm,
        )
        assert result.active_session is not None
        assert result.active_session.kind == kind
        assert result.active_session.party.id is None
        assert not result.active_session.ready
        assert result.clarification is not None
        assert any(option.key == "new" for option in result.clarification.options)
        runtime.assert_not_called()
        assert sessions.get_session(business, result.active_session.id).kind == kind


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [TxnKind.RECEIPT, TxnKind.PAYMENT])
async def test_money_transfer_requires_cash_or_digital(kind: TxnKind) -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, party, auth = (uuid4() for _ in range(4))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add(Party(id=party, business_id=business, name="Ravi", kind="BOTH", aliases=[]))
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        sessions = SessionService(db, settings, clock, catalogue)
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), MagicMock(),
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        draft = sessions.create_session(business, firm, kind, party_id=party, auth_session_id=auth)
        _, question = pipeline._next_clarification(principal, draft)
        assert question is not None
        db.commit()
        amount = await pipeline.answer_clarification(question.id, principal, value_text="500")
        assert amount.clarification is not None
        assert {option.key for option in amount.clarification.options} == {"CASH", "DIGITAL"}

        legacy = pipeline._session_repo.get_clarification(
            principal.business_id, amount.clarification.id,
        )
        assert legacy is not None
        legacy.payload = {
            **legacy.payload,
            "options": [
                *legacy.payload["options"],
                {"key": "UDHAAR", "label": "Udhaar (Credit)", "value": "UDHAAR"},
            ],
        }
        db.commit()
        with pytest.raises(DomainError, match="Choose cash or digital"):
            await pipeline.answer_clarification(
                amount.clarification.id, principal, option_key="UDHAAR",
            )
        cash = await pipeline.answer_clarification(
            amount.clarification.id, principal, option_key="CASH",
        )
        assert cash.active_session is not None
        assert cash.active_session.ready
        assert cash.active_session.amount_paise == 50000


async def _ask_new_product_confirmation(
    pipeline: UtterancePipeline, principal: Principal, question_id: UUID,
) -> UUID:
    name = await pipeline.answer_clarification(question_id, principal, option_key="new")
    assert name.clarification is not None
    unit = await pipeline.answer_clarification(
        name.clarification.id, principal, value_text="Test Rice",
    )
    assert unit.clarification is not None
    packaging = await pipeline.answer_clarification(
        unit.clarification.id, principal, value_text="kg",
    )
    assert packaging.clarification is not None
    confirm = await pipeline.answer_clarification(
        packaging.clarification.id, principal, option_key="loose",
    )
    assert confirm.clarification is not None
    return confirm.clarification.id


async def _complete_with_new_product(
    pipeline: UtterancePipeline, principal: Principal, question_id: UUID,
) -> SessionView:
    confirmation_id = await _ask_new_product_confirmation(pipeline, principal, question_id)
    cancelled = await pipeline.answer_clarification(
        confirmation_id, principal, option_key="no",
    )
    assert cancelled.active_session is not None
    assert not cancelled.active_session.lines
    assert cancelled.clarification is not None
    assert cancelled.clarification.id != confirmation_id
    assert any(option.key == "new" for option in cancelled.clarification.options)
    confirmation_id = await _ask_new_product_confirmation(
        pipeline, principal, cancelled.clarification.id,
    )
    created = await pipeline.answer_clarification(
        confirmation_id, principal, option_key="yes",
    )
    assert created.active_session is not None
    assert created.active_session.lines[0].product.label == "Test Rice"
    assert created.clarification is not None
    quantity = await pipeline.answer_clarification(
        created.clarification.id, principal, value_text="2 kg",
    )
    assert quantity.active_session is not None
    assert quantity.active_session.lines[0].quantity == "2"
    assert quantity.active_session.lines[0].unit == "kg"
    assert quantity.clarification is not None
    rate = await pipeline.answer_clarification(
        quantity.clarification.id, principal, value_text="50",
    )
    assert rate.clarification is not None
    finished = await pipeline.answer_clarification(
        rate.clarification.id, principal, value_text="udhaar",
    )
    assert finished.active_session is not None
    assert finished.active_session.total_paise == 10000
    assert finished.active_session.ready
    return finished.active_session


async def _add_another_item(
    pipeline: UtterancePipeline, principal: Principal, firm: UUID, draft: SessionView,
) -> None:
    started = await pipeline.handle(
        UtteranceRequest(
            text="add item", client_request_id=str(uuid4()),
            active_session_id=draft.id, active_session_version=draft.version,
        ),
        principal, firm,
    )
    assert started.active_session is not None
    assert len(started.active_session.lines) == 2
    assert started.active_session.party.id == draft.party.id
    assert started.clarification is not None
    product = await pipeline.answer_clarification(
        started.clarification.id, principal, value_text="Test Rice",
    )
    assert product.clarification is not None
    quantity = await pipeline.answer_clarification(
        product.clarification.id, principal, value_text="1 kg",
    )
    assert quantity.clarification is not None
    rate = await pipeline.answer_clarification(
        quantity.clarification.id, principal, value_text="50",
    )
    assert rate.active_session is not None
    assert rate.active_session.ready
    assert rate.active_session.total_paise == 15000


async def _complete_and_add(
    pipeline: UtterancePipeline, principal: Principal, question_id: UUID, firm: UUID,
) -> None:
    draft = await _complete_with_new_product(pipeline, principal, question_id)
    await _add_another_item(pipeline, principal, firm, draft)


async def _select_existing_product(
    pipeline: UtterancePipeline, principal: Principal, draft: SessionView, db: Session,
) -> None:
    _, question = pipeline._next_clarification(principal, draft)
    assert question is not None
    legacy = pipeline._session_repo.get_clarification(principal.business_id, question.id)
    assert legacy is not None
    legacy.kind = "PROVIDE_VALUE"
    legacy.payload = {**legacy.payload, "kind": "PROVIDE_VALUE", "options": []}
    db.commit()
    refreshed = await pipeline.answer_clarification(question.id, principal, value_text="Test Rice")
    assert refreshed.active_session is not None
    assert not refreshed.active_session.lines
    assert refreshed.clarification is not None
    assert refreshed.clarification.id != question.id
    assert refreshed.active_session.open_clarification is not None
    assert refreshed.active_session.open_clarification.id == refreshed.clarification.id
    result = await pipeline.answer_clarification(
        refreshed.clarification.id, principal, value_text="Test Rice",
    )
    assert result.active_session is not None
    assert result.active_session.party.label == "Sunil"
    assert result.active_session.lines[0].product.label == "Test Rice"
    assert result.active_session.lines[0].quantity is None
    assert result.clarification is not None


@pytest.mark.asyncio
async def test_interrupt_and_resume_multiple_orders_without_losing_questions() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, auth, ravi, sunil = (uuid4() for _ in range(5))
    with Session(engine, autoflush=False) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add(Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]))
        db.add_all([
            Party(id=ravi, business_id=business, name="Ravi", kind="CUSTOMER", aliases=[]),
            Party(id=sunil, business_id=business, name="Sunil", kind="CUSTOMER", aliases=[]),
        ])
        db.commit()
        clock, settings = Clock(), Settings(_env_file=None)
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        sessions = SessionService(db, settings, clock, catalogue)
        pipeline = UtterancePipeline(
            db, settings, clock, catalogue, sessions, MagicMock(), MagicMock(),
        )
        principal = Principal(
            user_id=uuid4(), business_id=business, auth_session_id=auth, username="test",
        )
        drafts = []
        for party in (ravi, sunil):
            draft = sessions.create_session(
                business, firm, TxnKind.SALE, party_id=party, auth_session_id=auth,
            )
            _, question = pipeline._next_clarification(principal, draft)
            assert question is not None
            db.commit()
            result = await pipeline.handle(
                UtteranceRequest(text="pause", client_request_id=str(uuid4()),
                                 active_session_id=draft.id, active_session_version=draft.version),
                principal, firm,
            )
            assert result.active_session is not None
            assert result.active_session.status == "PAUSED"
            assert result.clarification is None
            drafts.append((draft.id, question.id))

        result = await pipeline.handle(
            UtteranceRequest(text="resume order", client_request_id=str(uuid4())),
            principal, firm,
        )
        assert result.clarification is not None
        assert len(result.clarification.options) == 2
        resumed = await pipeline.answer_clarification(
            result.clarification.id, principal, value_text="Ravi",
        )
        assert resumed.active_session is not None
        assert resumed.active_session.id == drafts[0][0]
        assert resumed.active_session.status == "DRAFT"
        assert resumed.active_session.open_clarification is not None
        assert resumed.active_session.open_clarification.id == drafts[0][1]
        assert sessions.get_session(business, drafts[1][0]).status == "PAUSED"

        for _ in range(2):
            draft = sessions.create_session(
                business, firm, TxnKind.SALE, party_id=ravi, auth_session_id=auth,
            )
            sessions.transition(business, draft.id, draft.version, SessionEvent.PAUSE)
        again = await pipeline.handle(
            UtteranceRequest(text="resume order", client_request_id=str(uuid4())),
            principal, firm,
        )
        assert again.clarification is not None
        with pytest.raises(DomainError, match="multiple orders"):
            await pipeline.answer_clarification(
                again.clarification.id, principal, value_text="Ravi",
            )
        selected = next(opt for opt in again.clarification.options if "Ravi" in opt.label)
        resumed_without_question = await pipeline.answer_clarification(
            again.clarification.id, principal, option_key=selected.key,
        )
        assert resumed_without_question.clarification is not None
        assert resumed_without_question.active_session is not None
        assert resumed_without_question.active_session.open_clarification is not None
        product_question = resumed_without_question.clarification
        assert any(option.key == "new" for option in product_question.options)
        await _complete_and_add(pipeline, principal, product_question.id, firm)

        existing_draft = sessions.create_session(
            business, firm, TxnKind.SALE, party_id=sunil, auth_session_id=auth,
        )
        await _select_existing_product(pipeline, principal, existing_draft, db)
