"""Draft model, discriminated DraftOp operations, and pure apply_op / resolve_line_ref."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.errors import DomainError
from app.domain.matching import MatchCandidate, MatchStatus, decide, score


class TxnKind(StrEnum):
    """Supported transaction kinds."""

    SALE = "SALE"
    PURCHASE = "PURCHASE"
    RECEIPT = "RECEIPT"
    PAYMENT = "PAYMENT"
    OPENING = "OPENING"
    ADJUSTMENT = "ADJUSTMENT"
    REVERSAL = "REVERSAL"


class PaymentMode(StrEnum):
    """Supported payment modes."""

    CASH = "CASH"
    DIGITAL = "DIGITAL"
    UDHAAR = "UDHAAR"


class MatchState(StrEnum):
    """Provenance of a resolved entity slot."""

    VERIFIED = "VERIFIED"
    CHOSEN = "CHOSEN"
    LLM_UNVERIFIED = "LLM_UNVERIFIED"


class EntitySlot(BaseModel):
    """Party or product reference within a draft."""

    id: UUID | None = None
    mention: str | None = None
    options: list[UUID] = Field(default_factory=list)
    state: MatchState | None = None
    remember_alias: bool = False


class DraftLine(BaseModel):
    """Single item line in a SALE or PURCHASE draft."""

    line_id: str
    product: EntitySlot = Field(default_factory=EntitySlot)
    quantity: str | None = None
    unit: str | None = None
    rate_paise: int | None = None
    rate_unit: str | None = None
    rate_source: Literal["last_sale", "last_purchase", "demo_reference"] | None = None
    ungrounded: list[str] = Field(default_factory=list)


class PaymentPart(BaseModel):
    """One payment split; amount_paise=None denotes REMAINDER."""

    mode: PaymentMode
    amount_paise: int | None = None


class Draft(BaseModel):
    """Mutable-via-copy materialised state of a draft session."""

    kind: TxnKind
    firm_id: UUID
    party: EntitySlot = Field(default_factory=EntitySlot)
    lines: list[DraftLine] = Field(default_factory=list)
    payments: list[PaymentPart] = Field(default_factory=list)
    amount_paise: int | None = None
    note: str | None = None


class SetParty(BaseModel):
    """Set or replace the draft's party slot."""

    op: Literal["SET_PARTY"] = "SET_PARTY"
    party: EntitySlot


class AddLine(BaseModel):
    """Append a new line item to the draft."""

    op: Literal["ADD_LINE"] = "ADD_LINE"
    product: EntitySlot
    quantity: str | None = None
    unit: str | None = None
    rate_paise: int | None = None
    rate_unit: str | None = None
    ungrounded: list[str] = Field(default_factory=list)


class UpdateLine(BaseModel):
    """Update fields on an existing draft line."""

    op: Literal["UPDATE_LINE"] = "UPDATE_LINE"
    line_id: str
    product: EntitySlot | None = None
    quantity: str | None = None
    unit: str | None = None
    rate_paise: int | None = None
    rate_unit: str | None = None
    rate_source: Literal["last_sale", "last_purchase", "demo_reference"] | None = None
    ungrounded: list[str] | None = None


class RemoveLine(BaseModel):
    """Remove an existing line from the draft."""

    op: Literal["REMOVE_LINE"] = "REMOVE_LINE"
    line_id: str


class SetPayments(BaseModel):
    """Replace the draft's payment splits."""

    op: Literal["SET_PAYMENTS"] = "SET_PAYMENTS"
    parts: list[PaymentPart]


class SetAmount(BaseModel):
    """Set total amount for RECEIPT or PAYMENT drafts."""

    op: Literal["SET_AMOUNT"] = "SET_AMOUNT"
    amount_paise: int


class SetNote(BaseModel):
    """Set optional note on a draft."""

    op: Literal["SET_NOTE"] = "SET_NOTE"
    text: str


DraftOp = Annotated[
    SetParty | AddLine | UpdateLine | RemoveLine | SetPayments | SetAmount | SetNote,
    Field(discriminator="op"),
]


def _next_line_id(lines: list[DraftLine]) -> str:
    max_n = 0
    for line in lines:
        if line.line_id.startswith("L") and line.line_id[1:].isdigit():
            max_n = max(max_n, int(line.line_id[1:]))
    return f"L{max_n + 1}"


def apply_op(draft: Draft, op: DraftOp) -> Draft:
    """Apply a single DraftOp to a Draft, returning a new Draft."""
    updated = draft.model_copy(deep=True)
    if isinstance(op, SetParty):
        updated.party = op.party
    elif isinstance(op, AddLine):
        updated.lines.append(
            DraftLine(
                line_id=_next_line_id(updated.lines),
                product=op.product,
                quantity=op.quantity,
                unit=op.unit,
                rate_paise=op.rate_paise,
                rate_unit=op.rate_unit,
                ungrounded=list(op.ungrounded),
            )
        )
    elif isinstance(op, UpdateLine):
        _apply_update_line(updated, op)
    elif isinstance(op, RemoveLine):
        idx = _find_line_index(updated.lines, op.line_id)
        updated.lines.pop(idx)
    elif isinstance(op, SetPayments):
        updated.payments = list(op.parts)
    elif isinstance(op, SetAmount):
        updated.amount_paise = op.amount_paise
    elif isinstance(op, SetNote):
        updated.note = op.text
    return updated


def _find_line_index(lines: list[DraftLine], line_id: str) -> int:
    for idx, line in enumerate(lines):
        if line.line_id == line_id:
            return idx
    raise DomainError("UNKNOWN_LINE", f"Line '{line_id}' does not exist in draft.")


def _apply_update_line(draft: Draft, op: UpdateLine) -> None:
    idx = _find_line_index(draft.lines, op.line_id)
    line = draft.lines[idx]
    if op.product is not None:
        if line.product.id is not None and op.product.id != line.product.id:
            line.rate_paise = None
            line.rate_unit = None
            line.rate_source = None
        line.product = op.product
    if op.quantity is not None:
        line.quantity = op.quantity
    if op.unit is not None:
        line.unit = op.unit
    if op.rate_paise is not None:
        line.rate_paise = op.rate_paise
        line.rate_source = op.rate_source
    if op.rate_unit is not None:
        line.rate_unit = op.rate_unit
    if op.ungrounded is not None:
        line.ungrounded = list(op.ungrounded)


def resolve_line_ref(draft: Draft, ref: str) -> str | list[str]:
    """Resolve a line reference ('LAST', 'L2', or product mention) to line_id(s)."""
    if not draft.lines:
        return []
    cleaned = ref.strip()
    upper = cleaned.upper()
    if upper == "LAST":
        return draft.lines[-1].line_id
    for line in draft.lines:
        if line.line_id.upper() == upper:
            return line.line_id

    candidates = [
        MatchCandidate(
            id=UUID(int=idx + 1),
            label=line.line_id,
            keys=(line.product.mention or "",),
        )
        for idx, line in enumerate(draft.lines)
        if line.product.mention
    ]
    if not candidates:
        return []
    scored = score(cleaned, candidates, limit=len(candidates))
    decision = decide(scored, unique_min=75.0, margin_min=10.0, option_min=55.0)
    if decision.status == MatchStatus.UNIQUE and decision.best is not None:
        return decision.best.candidate.label
    if decision.status == MatchStatus.AMBIGUOUS:
        return [opt.candidate.label for opt in decision.options]
    return []
