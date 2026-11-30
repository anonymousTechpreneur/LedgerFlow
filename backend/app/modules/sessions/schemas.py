"""Sessions module DTOs and request/response contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.clarifications import Option, ValueType
from app.domain.draft import DraftOp, PaymentPart, TxnKind


class SessionCreateRequest(BaseModel):
    """Create a new manual draft session."""

    kind: TxnKind = TxnKind.SALE
    party_id: UUID | None = None


class SessionOpsRequest(BaseModel):
    """Apply one or more DraftOps with optimistic concurrency."""

    expected_version: int
    ops: list[DraftOp] = Field(min_length=1)


class SessionVersionRequest(BaseModel):
    """Expected version payload for pause/resume/cancel."""

    expected_version: int


class SessionConfirmRequest(BaseModel):
    """Confirm and commit a READY draft session."""

    expected_version: int
    acknowledged_warnings: list[str] = Field(default_factory=list)


class SlotView(BaseModel):
    """Party or product slot view."""

    id: UUID | None
    label: str | None
    state: str | None


class SessionLineView(BaseModel):
    """Evaluated line view inside SessionView."""

    line_id: str
    product: SlotView
    quantity: str | None
    unit: str | None
    qty_display: str | None
    rate_paise: int | None
    rate_unit: str | None
    rate_source: str | None = None
    amount_paise: int | None
    issues: list[dict[str, Any]] = Field(default_factory=list)


class ClarificationView(BaseModel):
    """Open clarification view."""

    id: UUID
    kind: str
    question: str
    options: list[Option] = Field(default_factory=list)
    expects: ValueType | None = None
    session_id: UUID | None = None


class SessionView(BaseModel):
    """Full draft session view."""

    id: UUID
    firm_id: UUID
    kind: str
    status: str
    version: int
    party: SlotView
    lines: list[SessionLineView]
    payments: list[PaymentPart]
    amount_paise: int | None = None
    note: str | None = None
    total_paise: int | None
    issues: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    ready: bool
    open_clarification: ClarificationView | None = None
    committed_txn_id: UUID | None = None
    updated_at: datetime


class SessionSummary(BaseModel):
    """Compact session chip summary for the home screen tabs."""

    id: UUID
    kind: str
    status: str
    party_label: str | None
    line_count: int
    total_paise: int | None
    updated_at: datetime
