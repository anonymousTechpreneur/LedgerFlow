from datetime import UTC, datetime
from uuid import UUID

from app.core.config import Settings
from app.domain.clarifications import Clarification, ClarificationKind
from app.domain.draft import TxnKind
from app.domain.matching import MatchCandidate
from app.modules.auth.schemas import Principal
from app.modules.catalogue.match_index import BusinessMatchIndex
from app.modules.intelligence.commands import (
    ApplyOpsCmd,
    AskClarificationCmd,
    NavigateCmd,
    NewSessionCmd,
    ResumeSessionCmd,
    RunQueryCmd,
    UnclearCmd,
)
from app.modules.intelligence.fast_path import try_fast_path
from app.modules.intelligence.grounding import apply_guards
from app.modules.intelligence.pipeline import UtterancePipeline
from app.modules.intelligence.schemas import IntentEnvelope
from app.modules.intelligence.shortlist import RefMap
from app.modules.intelligence.translator import OpenSessionInfo, TranslatorContext, translate
from app.modules.sessions.schemas import SessionView, SlotView


def _context() -> TranslatorContext:
    firm = MatchCandidate(UUID(int=1), "Main Firm", ("Main Firm",))
    return TranslatorContext(
        selected_firm_id=firm.id, active_session=None, active_draft=None,
        open_sessions=[], open_clarification=None,
        index=BusinessMatchIndex(version=1, firms=(firm,), parties=(), products=()),
        ref_map=RefMap(), settings=Settings(_env_file=None), ungrounded_paths=set(),
    )


def test_navigation_is_a_known_effect_without_llm() -> None:
    intent = try_fast_path("inventory kholo", False, False, None)
    assert intent is not None
    result = translate(intent, _context())
    assert isinstance(result[0], NavigateCmd)
    assert result[0].destination == "INVENTORY"
    reports = try_fast_path("reports kholo", False, False, None)
    assert reports is not None
    result = translate(reports, _context())
    assert isinstance(result[0], NavigateCmd)
    assert result[0].destination == "REPORTS"


def test_last_month_sales_can_be_asked_without_an_llm() -> None:
    intent = try_fast_path("pichhle mahine ki total sales batao", False, False, None)
    assert intent is not None
    result = translate(intent, _context())
    assert isinstance(result[0], RunQueryCmd)
    assert result[0].template == "SALES_SUMMARY"
    assert result[0].params["period"] == "LAST_MONTH"


def test_named_stock_and_balance_queries_do_not_need_a_model() -> None:
    ctx = _context()
    party = MatchCandidate(UUID(int=2), "Ramesh", ("Ramesh",))
    product = MatchCandidate(UUID(int=3), "Chana Dal", ("Chana Dal",))
    ctx.index = BusinessMatchIndex(
        version=1, firms=ctx.index.firms, parties=(party,), products=(product,),
    )
    for text, template, field, entity in [
        ("chana dal ka kitna stock bacha hai", "STOCK_LEVEL", "product_id", product),
        ("ramesh ka balance batao", "PARTY_BALANCE", "party_id", party),
    ]:
        intent = try_fast_path(text, False, False, None)
        assert intent is not None
        command = translate(intent, ctx)[0]
        assert isinstance(command, RunQueryCmd)
        assert command.template == template
        assert command.params[field] == str(entity.id)

    unknown = try_fast_path("unknown ka balance batao", False, False, None)
    assert unknown is not None
    assert isinstance(translate(unknown, ctx)[0], UnclearCmd)


def test_current_stock_query_does_not_need_a_model() -> None:
    intent = try_fast_path("current stock", False, True, None)
    assert intent is not None
    command = translate(intent, _context())[0]
    assert isinstance(command, RunQueryCmd)
    assert command.template == "STOCK_LEVEL"
    assert "product_id" not in command.params


def test_firm_switch_asks_for_explicit_choice() -> None:
    intent = try_fast_path("switch firm", False, False, None)
    assert intent is not None
    result = translate(intent, _context())
    assert isinstance(result[0], AskClarificationCmd)
    assert result[0].clarification.options[0].value == str(UUID(int=1))


def test_named_firm_switch_never_substitutes_an_unknown_firm() -> None:
    intent = try_fast_path("unknown firm par switch karo", False, False, None)
    assert intent is not None
    result = translate(intent, _context())
    assert isinstance(result[0], UnclearCmd)

    intent = try_fast_path("main firm par switch karo", False, False, None)
    assert intent is not None
    result = translate(intent, _context())
    assert isinstance(result[0], AskClarificationCmd)
    assert [option.value for option in result[0].clarification.options] == [str(UUID(int=1))]


def test_approximate_party_ledger_requires_explicit_selection() -> None:
    ctx = _context()
    party = MatchCandidate(UUID(int=2), "Shubham", ("Shubham",))
    ctx.index = BusinessMatchIndex(version=1, firms=ctx.index.firms, parties=(party,), products=())
    intent = IntentEnvelope.model_validate({
        "actions": [{
            "type": "NAVIGATE", "destination": "BALANCES", "party": {"mention": "Shubham Kumar"},
        }],
    })
    result = translate(intent, ctx)
    assert isinstance(result[0], AskClarificationCmd)
    assert result[0].clarification.resume["type"] == "NAVIGATE_PARTY"


def test_named_party_ledger_can_be_opened_without_llm() -> None:
    ctx = _context()
    party = MatchCandidate(UUID(int=2), "Ram Agarwal", ("Ram Agarwal",))
    ctx.index = BusinessMatchIndex(version=1, firms=ctx.index.firms, parties=(party,), products=())
    intent = try_fast_path("ram agarwal ka ledger kholo", False, False, None)
    assert intent is not None
    result = translate(intent, ctx)
    assert isinstance(result[0], NavigateCmd)
    assert result[0].party_id == party.id


def test_product_navigation_requires_grounded_and_unambiguous_name() -> None:
    ctx = _context()
    product = MatchCandidate(UUID(int=3), "New Rice", ("New Rice",))
    ctx.index = BusinessMatchIndex(
        version=1, firms=ctx.index.firms, parties=(), products=(product,),
    )
    intent = IntentEnvelope.model_validate({
        "actions": [{
            "type": "NAVIGATE", "destination": "INVENTORY", "product": {"mention": "New Rice"},
        }],
    })
    guarded = apply_guards(intent, "new rice kholo", [], ctx.ref_map)
    ctx.ungrounded_paths = guarded.ungrounded_paths
    result = translate(guarded.envelope, ctx)
    assert isinstance(result[0], NavigateCmd)
    assert result[0].product_id == product.id

    guarded = apply_guards(intent, "wheat kholo", [], ctx.ref_map)
    ctx.ungrounded_paths = guarded.ungrounded_paths
    assert isinstance(translate(guarded.envelope, ctx)[0], UnclearCmd)

    fuzzy = IntentEnvelope.model_validate({
        "actions": [{
            "type": "NAVIGATE", "destination": "INVENTORY",
            "product": {"mention": "New Rice Premium"},
        }],
    })
    ctx.ungrounded_paths = set()
    result = translate(fuzzy, ctx)
    assert isinstance(result[0], AskClarificationCmd)
    assert result[0].clarification.resume["type"] == "NAVIGATE_PRODUCT"


def test_named_product_can_be_opened_without_a_model() -> None:
    ctx = _context()
    product = MatchCandidate(UUID(int=3), "Chana Dal", ("Chana Dal",))
    ctx.index = BusinessMatchIndex(
        version=1, firms=ctx.index.firms, parties=(), products=(product,),
    )
    intent = try_fast_path("chana dal ka stock kholo", False, False, None)
    assert intent is not None
    result = translate(intent, ctx)[0]
    assert isinstance(result, NavigateCmd)
    assert result.product_id == product.id


def test_standalone_catalogue_creation_asks_for_name() -> None:
    for text in ("add customer", "add product", "add firm"):
        intent = try_fast_path(text, False, False, None)
        assert intent is not None
        result = translate(intent, _context())
        assert isinstance(result[0], AskClarificationCmd)
        assert "full name" in result[0].clarification.question


def test_creation_cannot_silently_discard_another_action() -> None:
    intent = IntentEnvelope.model_validate({
        "actions": [
            {"type": "CREATE_PRODUCT"},
            {"type": "CREATE_TRANSACTION", "kind": "SALE"},
        ],
    })
    assert isinstance(translate(intent, _context())[0], UnclearCmd)


def test_multiple_updates_to_one_draft_are_applied_together() -> None:
    ctx = _context()
    ctx.active_session = OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="DRAFT", version=3,
        party_id=None, party_label=None, line_count=0, has_content=True,
    )
    intent = IntentEnvelope.model_validate({
        "actions": [
            {"type": "SET_PARTY", "party": {"mention": "Ramesh"}},
            {"type": "ADD_ITEMS", "items": [{"product": {"mention": "rice"}}]},
        ],
    })
    commands = translate(intent, ctx)
    assert len(commands) == 1
    assert isinstance(commands[0], ApplyOpsCmd)
    assert commands[0].expected_version == 3
    assert [op.op for op in commands[0].ops] == ["SET_PARTY", "ADD_LINE"]


def test_multiple_new_orders_are_not_partially_started() -> None:
    intent = IntentEnvelope.model_validate({
        "actions": [
            {"type": "CREATE_TRANSACTION", "kind": "SALE"},
            {"type": "CREATE_TRANSACTION", "kind": "PURCHASE"},
        ],
    })
    commands = translate(intent, _context())
    assert len(commands) == 1
    assert isinstance(commands[0], UnclearCmd)


def test_missing_or_paused_order_gets_an_explicit_response() -> None:
    intent = IntentEnvelope.model_validate({
        "actions": [{"type": "SET_PARTY", "party": {"mention": "Ramesh"}}],
    })
    assert isinstance(translate(intent, _context())[0], UnclearCmd)
    ctx = _context()
    ctx.active_session = OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="PAUSED", version=3,
        party_id=None, party_label=None, line_count=0, has_content=True,
    )
    command = translate(intent, ctx)[0]
    assert isinstance(command, UnclearCmd)
    assert "Resume" in command.message


def test_pause_then_new_order_preserves_the_original_session() -> None:
    ctx = _context()
    ctx.active_session = OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="DRAFT", version=3,
        party_id=None, party_label=None, line_count=1, has_content=True,
    )
    intent = IntentEnvelope.model_validate({
        "actions": [
            {"type": "SESSION_CONTROL", "action": "PAUSE"},
            {"type": "CREATE_TRANSACTION", "kind": "PURCHASE"},
        ],
    })
    commands = translate(intent, ctx)
    assert len(commands) == 1
    assert isinstance(commands[0], NewSessionCmd)
    assert commands[0].pause_session_id == ctx.active_session.id
    assert commands[0].kind == TxnKind.PURCHASE


def test_resume_selects_paused_order_or_asks_when_multiple() -> None:
    ctx = _context()
    ctx.open_sessions = [
        OpenSessionInfo(
            id=UUID(int=i), kind=TxnKind.SALE, status="PAUSED", version=1,
            party_id=UUID(int=i + 10), party_label=f"Party {i}", line_count=1, has_content=True,
        )
        for i in (2, 3)
    ]
    intent = try_fast_path("pichhla order resume karo", False, False, None)
    assert intent is not None
    result = translate(intent, ctx)[0]
    assert isinstance(result, AskClarificationCmd)
    assert [option.value for option in result.clarification.options] == [
        str(s.id) for s in ctx.open_sessions
    ]
    ctx.active_session = ctx.open_sessions[0]
    assert translate(intent, ctx)[0] == ResumeSessionCmd(session_id=ctx.open_sessions[0].id)


def test_resume_approximate_party_requires_choice_even_for_one_order() -> None:
    ctx = _context()
    party = MatchCandidate(UUID(int=2), "Shubham", ("Shubham",))
    ctx.index = BusinessMatchIndex(version=1, firms=ctx.index.firms, parties=(party,), products=())
    ctx.open_sessions = [OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="PAUSED", version=1,
        party_id=party.id, party_label=party.label, line_count=1, has_content=True,
    )]
    intent = IntentEnvelope.model_validate({
        "actions": [{
            "type": "SESSION_CONTROL", "action": "RESUME",
            "party": {"mention": "Shubham Kumar"},
        }],
    })
    result = translate(intent, ctx)[0]
    assert isinstance(result, AskClarificationCmd)
    assert result.clarification.options[0].value == str(UUID(int=7))


def test_paused_order_can_resume_without_answering_its_pending_question() -> None:
    clarification = Clarification(
        kind=ClarificationKind.PROVIDE_VALUE, question="How much?", expects="QUANTITY", resume={},
    )
    intent = try_fast_path(
        "resume", False, True, clarification, active_session_paused=True,
    )
    assert intent is not None
    assert intent.actions[0].type == "SESSION_CONTROL"


def test_pausing_does_not_create_another_question() -> None:
    pipeline = object.__new__(UtterancePipeline)
    session = SessionView(
        id=UUID(int=1), firm_id=UUID(int=2), kind="SALE", status="PAUSED", version=1,
        party=SlotView(id=None, label=None, state=None), lines=[], payments=[], total_paise=None,
        issues=[{"code": "QUANTITY_MISSING"}], warnings=[], ready=False,
        updated_at=datetime.now(UTC),
    )
    principal = Principal(
        user_id=UUID(int=3), business_id=UUID(int=4), auth_session_id=UUID(int=5),
        username="test",
    )
    result, clarification = pipeline._next_clarification(principal, session)
    assert result is session
    assert clarification is None
