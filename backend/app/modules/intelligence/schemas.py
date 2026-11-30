"""Strict LLM output contracts (IntentEnvelope and discriminated Action union)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    """Base model forbidding unexpected fields from LLM outputs."""

    model_config = ConfigDict(extra="forbid")


class Value(Strict):
    """Numeric value paired with exact spoken source text for grounding."""

    value: Decimal
    source_text: str = Field(min_length=1, max_length=40)


class Mention(Strict):
    """Entity mention paired with optional shortlist ref (P1, C2, F1)."""

    mention: str = Field(min_length=1, max_length=80)
    ref: str | None = Field(default=None, pattern=r"^[PCF]\d{1,3}$")


class Item(Strict):
    """Spoken item in a transaction."""

    product: Mention
    quantity: Value | None = None
    unit: str | None = Field(default=None, max_length=20)
    rate: Value | None = None
    rate_unit: str | None = Field(default=None, max_length=20)


class Pay(Strict):
    """Spoken payment split."""

    mode: Literal["CASH", "DIGITAL", "UDHAAR"]
    amount: Value | None = None


LineRef = Annotated[str, Field(max_length=60)]


class CreateTransaction(Strict):
    """Start a new SALE or PURCHASE draft."""

    type: Literal["CREATE_TRANSACTION"] = "CREATE_TRANSACTION"
    kind: Literal["SALE", "PURCHASE"]
    firm: Mention | None = None
    party: Mention | None = None
    items: list[Item] = Field(default_factory=list, max_length=20)
    payments: list[Pay] = Field(default_factory=list, max_length=3)


class AddItems(Strict):
    """Append items to the active draft."""

    type: Literal["ADD_ITEMS"] = "ADD_ITEMS"
    items: list[Item] = Field(min_length=1, max_length=20)


class StartItem(Strict):
    """Ask for the details of another item in the active order."""

    type: Literal["START_ITEM"] = "START_ITEM"


class EditLine(Strict):
    """Edit quantity, unit, rate, or product on an existing line."""

    type: Literal["EDIT_LINE"] = "EDIT_LINE"
    line_ref: LineRef
    field: Literal["quantity", "unit", "rate", "product"]
    from_value: Value | None = None
    from_unit: str | None = Field(default=None, max_length=20)
    to_value: Value | None = None
    to_text: str | None = Field(default=None, max_length=60)


class RemoveLine(Strict):
    """Remove a line from the active draft."""

    type: Literal["REMOVE_LINE"] = "REMOVE_LINE"
    line_ref: LineRef


class SetParty(Strict):
    """Set or change the party on the active draft."""

    type: Literal["SET_PARTY"] = "SET_PARTY"
    party: Mention


class SetPayments(Strict):
    """Set payment modes/splits on the active draft."""

    type: Literal["SET_PAYMENTS"] = "SET_PAYMENTS"
    payments: list[Pay] = Field(min_length=1, max_length=3)
    replace_all: bool = False


class RecordMoney(Strict):
    """Start a RECEIPT or PAYMENT draft."""

    type: Literal["RECORD_MONEY"] = "RECORD_MONEY"
    kind: Literal["RECEIPT", "PAYMENT"]
    party: Mention | None = None
    amount: Value | None = None
    mode: Literal["CASH", "DIGITAL"] | None = None


class CreateParty(Strict):
    """Begin an explicitly confirmed new-party workflow."""

    type: Literal["CREATE_PARTY"] = "CREATE_PARTY"


class CreateProduct(Strict):
    """Begin an explicitly confirmed new-product workflow."""

    type: Literal["CREATE_PRODUCT"] = "CREATE_PRODUCT"


class CreateFirm(Strict):
    """Begin an explicitly confirmed new-firm workflow."""

    type: Literal["CREATE_FIRM"] = "CREATE_FIRM"


class Navigate(Strict):
    """Navigate to one of the application's known screens."""

    type: Literal["NAVIGATE"] = "NAVIGATE"
    destination: Literal["HOME", "BALANCES", "INVENTORY", "HISTORY", "REPORTS", "SETTINGS"]
    party: Mention | None = None
    product: Mention | None = None


class SwitchFirm(Strict):
    """Request an explicitly chosen firm switch."""

    type: Literal["SWITCH_FIRM"] = "SWITCH_FIRM"
    firm: Mention | None = None


class SessionControl(Strict):
    """Pause, resume, cancel, or start a new session."""

    type: Literal["SESSION_CONTROL"] = "SESSION_CONTROL"
    action: Literal["PAUSE", "RESUME", "CANCEL", "NEW"]
    party: Mention | None = None


class Query(Strict):
    """Business query mapped to a deterministic template or FREEFORM."""

    type: Literal["QUERY"] = "QUERY"
    template: Literal[
        "PARTY_BALANCE",
        "PARTY_STATEMENT",
        "STOCK_LEVEL",
        "LOW_STOCK",
        "SALES_SUMMARY",
        "PURCHASE_SUMMARY",
        "TOP_DEBTORS",
        "SUPPLIER_DUES",
        "TXN_SEARCH",
        "FREEFORM",
    ]
    party: Mention | None = None
    product: Mention | None = None
    period: Literal[
        "TODAY", "YESTERDAY", "THIS_WEEK", "LAST_WEEK", "THIS_MONTH", "LAST_MONTH", "ALL"
    ] | None = None
    question: str = Field(default="", max_length=300)


class Confirm(Strict):
    """Confirm and commit the active draft."""

    type: Literal["CONFIRM"] = "CONFIRM"


class Reject(Strict):
    """Reject / say no to a pending prompt."""

    type: Literal["REJECT"] = "REJECT"


class AnswerClarification(Strict):
    """Answer an open clarification."""

    type: Literal["ANSWER_CLARIFICATION"] = "ANSWER_CLARIFICATION"
    option_key: str | None = None
    value: Value | None = None
    unit: str | None = None
    text: str | None = Field(default=None, max_length=80)


class ClarificationInterpretation(Strict):
    """Extract only the answer to an existing question, with spoken evidence."""

    option_key: str | None = None
    choice_source: str | None = Field(default=None, max_length=120)
    value: Decimal | None = None
    value_source: str | None = Field(default=None, max_length=40)
    unit: str | None = Field(default=None, max_length=20)
    text: str | None = Field(default=None, max_length=120)


class DraftEditInterpretation(Strict):
    """Proposed single-field draft edit with exact evidence from the request."""

    field: Literal["quantity", "rate"] | None = None
    field_source: str | None = Field(default=None, max_length=60)
    value: Decimal | None = None
    value_source: str | None = Field(default=None, max_length=40)


class UndoLast(Strict):
    """Reverse the most recent posted transaction."""

    type: Literal["UNDO_LAST_TRANSACTION"] = "UNDO_LAST_TRANSACTION"
    party: Mention | None = None


class NotForSystem(Strict):
    """Speech not addressed to LedgerFlow."""

    type: Literal["NOT_FOR_SYSTEM"] = "NOT_FOR_SYSTEM"


class Unclear(Strict):
    """Ambiguous or unparseable utterance."""

    type: Literal["UNCLEAR"] = "UNCLEAR"
    reason: str = Field(max_length=200)


Action = Annotated[
    CreateTransaction
    | AddItems
    | StartItem
    | EditLine
    | RemoveLine
    | SetParty
    | SetPayments
    | RecordMoney
    | CreateParty
    | CreateProduct
    | CreateFirm
    | Navigate
    | SwitchFirm
    | SessionControl
    | Query
    | Confirm
    | Reject
    | AnswerClarification
    | UndoLast
    | NotForSystem
    | Unclear,
    Field(discriminator="type"),
]


class IntentEnvelope(Strict):
    """Top-level structured output returned by the Intent Agent or fast path."""

    actions: list[Action] = Field(min_length=1, max_length=3)
    ignored_segments: list[str] = Field(default_factory=list, max_length=5)
    uncertain_fields: list[str] = Field(default_factory=list, max_length=10)
