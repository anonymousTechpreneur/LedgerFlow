from unittest.mock import MagicMock
from uuid import UUID

import pytest

from app.core.config import Settings
from app.core.errors import DomainError, LedgerFlowError
from app.domain.clarifications import Clarification, ClarificationKind, Option, from_issue
from app.domain.draft import (
    Draft, DraftLine, EntitySlot, PaymentMode, PaymentPart, SetPayments, TxnKind, UpdateLine,
    apply_op,
)
from app.domain.issues import IssueCode
from app.domain.matching import MatchCandidate
from app.domain.numbers_hi import extract_numbers
from app.domain.text import normalize
from app.domain.validation import ValidationContext, evaluate
from app.modules.auth.schemas import Principal
from app.modules.catalogue.match_index import BusinessMatchIndex
from app.modules.intelligence.commands import ApplyOpsCmd, NewSessionCmd, UnclearCmd
from app.modules.intelligence.fast_path import try_fast_path
from app.modules.intelligence.grounding import apply_guards
from app.modules.intelligence.pipeline import (
    UtterancePipeline, UtteranceRequest, _apply_explicit_line_total,
)
from app.modules.intelligence.schemas import CreateTransaction, IntentEnvelope, Unclear
from app.modules.intelligence.shortlist import RefMap
from app.modules.intelligence.translator import OpenSessionInfo, TranslatorContext, translate


def _context(*, ungrounded: set[str] | None = None) -> TranslatorContext:
    firm = MatchCandidate(UUID(int=1), "Main Firm", ("Main Firm",))
    return TranslatorContext(
        selected_firm_id=firm.id,
        active_session=None,
        active_draft=None,
        open_sessions=[],
        open_clarification=None,
        index=BusinessMatchIndex(version=1, firms=(firm,), parties=(), products=()),
        ref_map=RefMap(),
        settings=Settings(_env_file=None),
        ungrounded_paths=ungrounded or set(),
    )


def test_unknown_firm_does_not_create_transaction_in_selected_firm() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION",
            "kind": "PURCHASE",
            "firm": {"mention": "Unknown Firm"},
        }],
    })
    assert isinstance(translate(envelope, _context())[0], UnclearCmd)


def test_adding_items_without_order_does_not_assume_sale() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{"type": "ADD_ITEMS", "items": [{"product": {"mention": "rice"}}]}],
    })
    command = translate(envelope, _context())[0]
    assert isinstance(command, UnclearCmd)
    assert "sale or purchase" in command.message


def test_ungrounded_payment_does_not_become_a_remainder() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION",
            "kind": "SALE",
            "payments": [{"mode": "CASH", "amount": None}],
        }],
    })
    commands = translate(envelope, _context(ungrounded={"actions[0].payments[0].amount"}))
    assert len(commands) == 1
    assert isinstance(commands[0], UnclearCmd)


def test_replacing_split_payment_requires_explicit_instruction() -> None:
    ctx = _context()
    ctx.active_session = OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="DRAFT", version=1,
        party_id=None, party_label=None, line_count=1, has_content=True,
    )
    ctx.active_draft = Draft(kind=TxnKind.SALE, firm_id=ctx.selected_firm_id, payments=[
        PaymentPart(mode=PaymentMode.CASH, amount_paise=100),
        PaymentPart(mode=PaymentMode.DIGITAL, amount_paise=200),
    ])
    ambiguous = try_fast_path("change payment to 10 cash", False, True, None)
    assert ambiguous is not None
    assert isinstance(translate(ambiguous, ctx)[0], UnclearCmd)

    explicit = try_fast_path("replace all payments with 10 cash", False, True, None)
    assert explicit is not None
    assert isinstance(translate(explicit, ctx)[0], ApplyOpsCmd)

    guessed = IntentEnvelope.model_validate({"actions": [{
        "type": "SET_PAYMENTS", "replace_all": True, "payments": [{"mode": "CASH"}],
    }]})
    for text in ("cash", "do not replace all payments with cash"):
        guarded = apply_guards(guessed, text, [], RefMap())
        assert isinstance(translate(guarded.envelope, ctx)[0], UnclearCmd)


def test_explicit_rate_edit_clears_only_the_rate_grounding_issue() -> None:
    ctx = _context()
    ctx.active_session = OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="DRAFT", version=1,
        party_id=None, party_label=None, line_count=1, has_content=True,
    )
    ctx.active_draft = Draft(kind=TxnKind.SALE, firm_id=ctx.selected_firm_id, lines=[
        DraftLine(line_id="L1", product=EntitySlot(mention="badam"), quantity="2",
                  unit="kg", rate_paise=500, ungrounded=["quantity", "rate"]),
    ])
    envelope = try_fast_path("change badam rate to 6.50", False, True, None)
    assert envelope is not None
    command = translate(envelope, ctx)[0]
    assert isinstance(command, ApplyOpsCmd)
    updated = apply_op(ctx.active_draft, command.ops[0])
    assert updated.lines[0].rate_paise == 650
    assert updated.lines[0].ungrounded == ["quantity"]


def test_rate_edit_rejects_an_incorrect_original_rate() -> None:
    ctx = _context()
    ctx.active_session = OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="DRAFT", version=1,
        party_id=None, party_label=None, line_count=1, has_content=True,
    )
    ctx.active_draft = Draft(kind=TxnKind.SALE, firm_id=ctx.selected_firm_id, lines=[
        DraftLine(line_id="L1", product=EntitySlot(mention="badam"), rate_paise=500),
    ])
    envelope = IntentEnvelope.model_validate({"actions": [{
        "type": "EDIT_LINE", "line_ref": "badam", "field": "rate",
        "from_value": {"value": 4, "source_text": "4"},
        "to_value": {"value": 6, "source_text": "6"},
    }]})
    assert isinstance(translate(envelope, ctx)[0], UnclearCmd)


@pytest.mark.parametrize("template,entity", [
    ("PARTY_BALANCE", "party"),
    ("STOCK_LEVEL", "product"),
])
def test_unknown_named_query_does_not_return_unfiltered_results(template: str, entity: str) -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{"type": "QUERY", "template": template, entity: {"mention": "Unknown Name"}}],
    })
    assert isinstance(translate(envelope, _context())[0], UnclearCmd)


def test_report_rejects_a_product_filter_it_cannot_apply() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "QUERY", "template": "SALES_SUMMARY", "product": {"mention": "rice"},
        }],
    })
    assert isinstance(translate(envelope, _context())[0], UnclearCmd)


def test_unit_only_answer_preserves_existing_quantity() -> None:
    pipeline = object.__new__(UtterancePipeline)
    op = pipeline._build_fill_op(
        {"issue_code": "UNIT_MISSING", "line_id": "L1"}, None, "kilo", None
    )
    assert isinstance(op, UpdateLine)
    assert op.unit == "kg"
    assert op.quantity is None


def test_clarification_does_not_truncate_fractional_paise() -> None:
    pipeline = object.__new__(UtterancePipeline)
    with pytest.raises(DomainError, match="More than 2 decimal"):
        pipeline._build_fill_op({"issue_code": "AMOUNT_MISSING"}, None, "10.999", None)


@pytest.mark.parametrize(("path", "remaining"), [
    ("lines.L1.quantity", "rate"), ("lines.L1.rate", "quantity"),
])
def test_answering_one_uncertain_field_preserves_the_other(path: str, remaining: str) -> None:
    pipeline = object.__new__(UtterancePipeline)
    draft = Draft(
        kind=TxnKind.SALE, firm_id=UUID(int=1),
        lines=[DraftLine(
            line_id="L1", quantity="2", unit="kg", rate_paise=2000,
            ungrounded=["quantity", "rate"],
        )],
    )
    op = pipeline._build_fill_op(
        {"issue_code": "UNGROUNDED_VALUE", "line_id": "L1", "path": path},
        None, "5", None, draft.lines[0].ungrounded,
    )
    assert isinstance(op, UpdateLine)
    updated = apply_op(draft, op)
    assert updated.lines[0].ungrounded == [remaining]
    result = evaluate(
        updated, ValidationContext(products={}, party_exists=lambda _: True, stock_base={}),
    )
    assert any(
        issue.code == IssueCode.UNGROUNDED_VALUE and issue.path.endswith(f".{remaining}")
        for issue in result.blocking
    )


def test_unknown_party_does_not_resume_an_unrelated_paused_order() -> None:
    ctx = _context()
    ctx.open_sessions = [OpenSessionInfo(
        id=UUID(int=7), kind=TxnKind.SALE, status="PAUSED", version=1,
        party_id=UUID(int=8), party_label="Another party", line_count=1, has_content=True,
    )]
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "SESSION_CONTROL", "action": "RESUME", "party": {"mention": "Unknown"},
        }],
    })
    assert isinstance(translate(envelope, ctx)[0], UnclearCmd)


def test_model_cannot_replace_spoken_name_with_existing_party() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION", "kind": "SALE",
            "party": {"mention": "Ramesh", "ref": "C1"},
        }],
    })
    refs = RefMap(parties={"C1": UUID(int=8)})
    guarded = apply_guards(envelope, "shubham ko maal becha", [], refs)
    ctx = _context(ungrounded=guarded.ungrounded_paths)
    assert "actions[0].party" in guarded.ungrounded_paths
    assert isinstance(translate(guarded.envelope, ctx)[0], UnclearCmd)


@pytest.mark.parametrize(("action", "path"), [
    (
        {"type": "CREATE_TRANSACTION", "kind": "SALE",
         "items": [{"product": {"mention": "Rice", "ref": "P1"}}]},
        "actions[0].items[0].product",
    ),
    (
        {"type": "QUERY", "template": "STOCK_LEVEL",
         "product": {"mention": "Rice", "ref": "P1"}},
        "actions[0].product",
    ),
])
def test_model_cannot_replace_spoken_product(
    action: dict[str, object], path: str,
) -> None:
    envelope = IntentEnvelope.model_validate({"actions": [action]})
    refs = RefMap(products={"P1": UUID(int=8)})
    guarded = apply_guards(envelope, "wheat ka stock", [], refs)
    assert path in guarded.ungrounded_paths
    ctx = _context(ungrounded=guarded.ungrounded_paths)
    assert isinstance(translate(guarded.envelope, ctx)[0], UnclearCmd)


def test_model_cannot_assume_a_payment_mode() -> None:
    sale = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION", "kind": "SALE",
            "payments": [{"mode": "CASH"}],
        }],
    })
    guarded = apply_guards(sale, "ravi ko maal becha", [], RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    assert not command.ops
    assert not apply_guards(sale, "cash se becha", [], RefMap()).ungrounded_paths

    receipt = IntentEnvelope.model_validate({
        "actions": [{"type": "RECORD_MONEY", "kind": "RECEIPT", "mode": "CASH"}],
    })
    guarded = apply_guards(receipt, "payment received", [], RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    assert not command.ops


def test_unspoken_payment_does_not_discard_transaction_draft() -> None:
    sale = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION", "kind": "PURCHASE",
            "party": {"mention": "Shubham"},
            "items": [{
                "product": {"mention": "badam"},
                "quantity": {"value": 5, "source_text": "5kg"}, "unit": "kg",
            }],
            "payments": [{"mode": "CASH", "amount": {"value": 500, "source_text": "500rs"}}],
        }],
    })
    text = normalize("shubham ne 500rs me 5kg badam liye")
    guarded = apply_guards(sale, text, extract_numbers(text), RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    assert len(command.ops) == 2
    assert command.ops[1].quantity == "5"
    assert command.ops[1].unit == "kg"
    assert not any(isinstance(op, SetPayments) for op in command.ops)
    _apply_explicit_line_total([command], text)
    assert command.kind == TxnKind.SALE
    assert command.ops[1].rate_paise == 10000
    assert command.ops[1].rate_unit == "kg"
    draft = Draft(kind=TxnKind.SALE, firm_id=command.firm_id)
    for op in command.ops:
        draft = apply_op(draft, op)
    issues = evaluate(
        draft, ValidationContext(products={}, party_exists=lambda _: True, stock_base={}),
    ).blocking
    payment_issue = next(issue for issue in issues if issue.code == IssueCode.PAYMENT_MISSING)
    assert from_issue(payment_issue, draft, str).question == "How was this paid?"


@pytest.mark.parametrize(("quantity", "expected"), [("5", 10000), ("3", None)])
def test_stated_total_is_not_mistaken_for_a_unit_rate(quantity: str, expected: int | None) -> None:
    envelope = IntentEnvelope.model_validate({"actions": [{
        "type": "CREATE_TRANSACTION", "kind": "SALE",
        "items": [{
            "product": {"mention": "badam"},
            "quantity": {"value": int(quantity), "source_text": f"{quantity}kg"},
            "unit": "kg",
            "rate": {"value": 500, "source_text": "500rs"},
        }],
    }]})
    text = normalize(f"500rs me {quantity}kg badam liye")
    guarded = apply_guards(envelope, text, extract_numbers(text), RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    _apply_explicit_line_total([command], text)
    line = command.ops[0]
    assert line.rate_paise == expected
    assert ("rate" in line.ungrounded) == (expected is None)


def test_total_is_not_assigned_to_one_item_when_other_goods_are_mentioned() -> None:
    envelope = IntentEnvelope.model_validate({"actions": [{
        "type": "CREATE_TRANSACTION", "kind": "SALE",
        "items": [{
            "product": {"mention": "badam"},
            "quantity": {"value": 5, "source_text": "5kg"}, "unit": "kg",
            "rate": {"value": 500, "source_text": "500rs"},
        }],
    }]})
    text = normalize("500rs me 5kg badam aur kaju liye")
    guarded = apply_guards(envelope, text, extract_numbers(text), RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    _apply_explicit_line_total([command], text)
    assert command.ops[0].rate_paise is None
    assert "rate" in command.ops[0].ungrounded


def test_invalid_split_does_not_leave_a_misleading_remainder() -> None:
    sale = IntentEnvelope.model_validate({"actions": [{
        "type": "CREATE_TRANSACTION", "kind": "SALE",
        "payments": [
            {"mode": "CASH"},
            {"mode": "DIGITAL", "amount": {"value": 300, "source_text": "300"}},
        ],
    }]})
    text = normalize("cash se 500 ka maal liya")
    guarded = apply_guards(sale, text, extract_numbers(text), RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    assert not any(isinstance(op, SetPayments) for op in command.ops)


def test_spoken_rate_with_currency_and_unit_is_grounded() -> None:
    envelope = IntentEnvelope.model_validate({"actions": [{
        "type": "CREATE_TRANSACTION", "kind": "PURCHASE",
        "items": [{
            "product": {"mention": "badam"},
            "quantity": {"value": 2, "source_text": "2 kg"}, "unit": "kg",
            "rate": {"value": 80, "source_text": "80 rupaye kilo"}, "rate_unit": "kilo",
        }],
    }]})
    text = normalize("shubham se 2 kg badam 80 rupaye kilo kharida")
    guarded = apply_guards(envelope, text, extract_numbers(text), RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    _apply_explicit_line_total([command], text)
    assert command.kind == TxnKind.PURCHASE
    assert command.ops[0].rate_paise == 8000


@pytest.mark.parametrize("text", ["payment 5000", "payment 500.5"])
def test_model_cannot_ground_a_number_inside_another_number(text: str) -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "RECORD_MONEY", "kind": "RECEIPT",
            "amount": {"value": 500, "source_text": "500"},
        }],
    })
    guarded = apply_guards(envelope, text, [], RefMap())
    assert "actions[0].amount" in guarded.ungrounded_paths
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    assert not command.ops


@pytest.mark.parametrize(("action", "text"), [
    ({"type": "CONFIRM"}, "show my stock"),
    ({"type": "ANSWER_CLARIFICATION", "option_key": "yes"}, "show my stock"),
    ({"type": "ANSWER_CLARIFICATION", "text": "Ramesh"}, "Shubham"),
    ({"type": "ANSWER_CLARIFICATION", "text": "500"}, "5000"),
    ({"type": "ANSWER_CLARIFICATION", "unit": "kg",
      "value": {"value": 5, "source_text": "5"}}, "5 pieces"),
])
def test_model_cannot_invent_confirmation_or_clarification(
    action: dict[str, object], text: str,
) -> None:
    envelope = IntentEnvelope.model_validate({"actions": [action]})
    guarded = apply_guards(envelope, text, [], RefMap())
    assert isinstance(guarded.envelope.actions[0], Unclear)


def test_model_cannot_invent_a_draft_line_or_edited_unit() -> None:
    edit = IntentEnvelope.model_validate({
        "actions": [{"type": "EDIT_LINE", "line_ref": "L2", "field": "unit", "to_text": "kg"}],
    })
    guarded = apply_guards(edit, "change rice to pieces", [], RefMap())
    assert "actions[0].line_ref" in guarded.ungrounded_paths
    assert "actions[0].to_text" in guarded.ungrounded_paths
    assert isinstance(translate(guarded.envelope, _context(
        ungrounded=guarded.ungrounded_paths,
    ))[0], UnclearCmd)

    remove = IntentEnvelope.model_validate({
        "actions": [{"type": "REMOVE_LINE", "line_ref": "LAST"}],
    })
    assert "actions[0].line_ref" in apply_guards(
        remove, "remove rice", [], RefMap(),
    ).ungrounded_paths
    assert not apply_guards(remove, "remove last item", [], RefMap()).ungrounded_paths


def test_spoken_option_label_requires_a_unique_match() -> None:
    clarification = Clarification(
        kind=ClarificationKind.CHOOSE_ONE, question="Which party?",
        options=[Option(key="1", label="Ramesh"), Option(key="2", label="Shubham")],
        resume={},
    )
    result = try_fast_path("shubham", False, True, clarification)
    assert result is not None
    assert result.actions[0].type == "ANSWER_CLARIFICATION"
    assert result.actions[0].option_key == "2"
    clarification.options.append(Option(key="3", label="Shubham"))
    assert try_fast_path("shubham", False, True, clarification) is None


def test_spoken_ordinal_selects_actual_option_key() -> None:
    clarification = Clarification(
        kind=ClarificationKind.CHOOSE_ONE, question="Payment mode?",
        options=[Option(key="CASH", label="Cash"), Option(key="DIGITAL", label="Digital")],
        resume={},
    )
    result = try_fast_path("first", False, True, clarification)
    assert result is not None
    assert result.actions[0].type == "ANSWER_CLARIFICATION"
    assert result.actions[0].option_key == "CASH"


@pytest.mark.parametrize("text", [
    "upi se", "phone pe se", "google pay", "bank transfer",
    "यूपीआई", "फोन पे", "गूगल पे", "बैंक ट्रांसफर",
])
def test_spoken_digital_payment_is_understood_without_model(text: str) -> None:
    clarification = Clarification(
        kind=ClarificationKind.CHOOSE_ONE, question="Payment mode?",
        options=[Option(key="CASH", label="Cash"), Option(key="DIGITAL", label="Digital")],
        resume={},
    )
    result = try_fast_path(normalize(text), False, True, clarification)
    assert result is not None
    assert result.actions[0].type == "ANSWER_CLARIFICATION"
    assert result.actions[0].option_key == "DIGITAL"


def test_model_cannot_confirm_via_free_text_clarification() -> None:
    clarification = Clarification(
        kind=ClarificationKind.CONFIRM_ACTION, question="Save?",
        options=[Option(key="yes", label="Yes"), Option(key="no", label="No")], resume={},
    )
    envelope = IntentEnvelope.model_validate({
        "actions": [{"type": "ANSWER_CLARIFICATION", "text": "yes"}],
    })
    guarded = apply_guards(envelope, "do not say yes", [], RefMap(), clarification)
    assert isinstance(guarded.envelope.actions[0], Unclear)


def test_explicit_confirmation_remains_available_without_model() -> None:
    result = try_fast_path("confirm", True, True, None)
    assert result is not None
    assert result.actions[0].type == "CONFIRM"


def test_model_cannot_assume_quantity_or_rate_unit() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION", "kind": "SALE",
            "items": [{
                "product": {"mention": "rice"}, "unit": "kg",
                "rate": {"value": 20, "source_text": "20"}, "rate_unit": "piece",
            }],
        }],
    })
    guarded = apply_guards(envelope, "rice 20 kilo", [], RefMap())
    action = guarded.envelope.actions[0]
    assert isinstance(action, CreateTransaction)
    assert action.items[0].unit == "kg"
    assert action.items[0].rate is None
    assert action.items[0].rate_unit is None
    assert "actions[0].items[0].rate" in guarded.ungrounded_paths

    guarded = apply_guards(envelope, "rice 20", [], RefMap())
    action = guarded.envelope.actions[0]
    assert isinstance(action, CreateTransaction)
    assert action.items[0].unit is None
    assert "actions[0].items[0].unit" in guarded.ungrounded_paths


@pytest.mark.parametrize(("text", "unit", "rate_unit", "issue_code", "question"), [
    ("rice 2 20", "kg", None, IssueCode.UNIT_MISSING, "What is the unit?"),
    ("rice 2 kilo 20", "kg", "piece", IssueCode.UNGROUNDED_VALUE,
     "What is the rate per unit (in ₹)?"),
])
def test_ungrounded_units_become_blocking_draft_questions(
    text: str, unit: str, rate_unit: str | None, issue_code: IssueCode, question: str,
) -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION", "kind": "SALE",
            "items": [{
                "product": {"mention": "rice"},
                "quantity": {"value": 2, "source_text": "2"}, "unit": unit,
                "rate": {"value": 20, "source_text": "20"}, "rate_unit": rate_unit,
            }],
        }],
    })
    guarded = apply_guards(envelope, text, [], RefMap())
    command = translate(guarded.envelope, _context(ungrounded=guarded.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    draft = Draft(kind=TxnKind.SALE, firm_id=command.firm_id)
    for op in command.ops:
        draft = apply_op(draft, op)
    result = evaluate(
        draft, ValidationContext(products={}, party_exists=lambda _: True, stock_base={}),
    )
    issue = next(issue for issue in result.blocking if issue.code == issue_code)
    assert from_issue(issue, draft, str).question == question
    assert not result.ready


def test_multi_item_values_must_belong_to_their_product_clause() -> None:
    envelope = IntentEnvelope.model_validate({
        "actions": [{
            "type": "CREATE_TRANSACTION", "kind": "SALE",
            "items": [
                {"product": {"mention": "rice"}, "quantity": {"value": 2, "source_text": "2"},
                 "unit": "kg", "rate": {"value": 20, "source_text": "20"}},
                {"product": {"mention": "sugar"}, "quantity": {"value": 3, "source_text": "3"},
                 "unit": "kg", "rate": {"value": 40, "source_text": "40"}},
            ],
        }],
    })
    correct = apply_guards(envelope, "rice 2 kg 20 aur sugar 3 kg 40", [], RefMap())
    assert not correct.ungrounded_paths

    swapped = apply_guards(envelope, "rice 3 kg 40 aur sugar 2 kg 20", [], RefMap())
    assert {
        "actions[0].items[0].quantity", "actions[0].items[0].rate",
        "actions[0].items[1].quantity", "actions[0].items[1].rate",
    }.issubset(swapped.ungrounded_paths)
    command = translate(swapped.envelope, _context(ungrounded=swapped.ungrounded_paths))[0]
    assert isinstance(command, NewSessionCmd)
    draft = Draft(kind=TxnKind.SALE, firm_id=command.firm_id)
    for op in command.ops:
        draft = apply_op(draft, op)
    result = evaluate(
        draft, ValidationContext(products={}, party_exists=lambda _: True, stock_base={}),
    )
    ungrounded_issues = [
        issue for issue in result.blocking if issue.code == IssueCode.UNGROUNDED_VALUE
    ]
    assert len(ungrounded_issues) == 4

    ambiguous = apply_guards(envelope, "rice 2 kg 20 sugar 3 kg 40", [], RefMap())
    assert "actions[0].items[0].quantity" in ambiguous.ungrounded_paths
    assert "actions[0].items[1].rate" in ambiguous.ungrounded_paths


@pytest.mark.asyncio
async def test_duplicate_request_without_active_session_fails_explicitly() -> None:
    pipeline = object.__new__(UtterancePipeline)
    pipeline._db = MagicMock()
    pipeline._db.scalar.return_value = object()
    principal = Principal(
        user_id=UUID(int=1), business_id=UUID(int=2),
        auth_session_id=UUID(int=3), username="test",
    )
    with pytest.raises(LedgerFlowError) as exc:
        await pipeline.handle(
            UtteranceRequest(text="record a sale", client_request_id="same-request"),
            principal,
            UUID(int=4),
        )
    assert exc.value.code == "REQUEST_ALREADY_RECEIVED"
    assert exc.value.http_status == 409
