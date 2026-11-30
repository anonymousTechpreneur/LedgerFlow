"""Ledger module DTOs and request/response models."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.domain.draft import PaymentPart


class TransactionLineView(BaseModel):
    """Confirmed transaction line."""

    line_no: int
    product_id: UUID
    product_name: str
    entered_qty: str
    entered_unit: str
    qty_base: int
    qty_display: str
    rate_paise: int
    rate_unit: str
    amount_paise: int


class TransactionView(BaseModel):
    """Full confirmed transaction view."""

    id: UUID
    firm_id: UUID
    party_id: UUID | None
    party_name: str | None
    kind: str
    txn_no: str
    status: str
    total_paise: int
    reverses_txn_id: UUID | None = None
    reversed_by_txn_id: UUID | None = None
    note: str | None = None
    confirmed_at: datetime
    lines: list[TransactionLineView] = Field(default_factory=list)
    payments: list[PaymentPart] = Field(default_factory=list)


class TransactionSummary(BaseModel):
    """Compact transaction row for lists and recent history."""

    id: UUID
    firm_id: UUID
    party_id: UUID | None
    party_name: str | None
    kind: str
    txn_no: str
    status: str
    total_paise: int
    confirmed_at: datetime


class PartyBalanceView(BaseModel):
    """Per-firm party balance summary."""

    party_id: UUID
    party_name: str
    party_kind: str
    locality: str | None
    balance_paise: int
    last_activity_at: datetime | None


class StatementEntryView(BaseModel):
    """Single row in a party ledger statement."""

    transaction_id: UUID
    txn_no: str
    kind: str
    entry_type: str
    amount_signed: int
    running_balance_paise: int
    confirmed_at: datetime


class PartyStatementView(BaseModel):
    """Full party ledger statement for a firm."""

    firm_id: UUID
    party_id: UUID
    party_name: str
    opening_paise: int
    closing_paise: int
    entries: list[StatementEntryView]


class StockRowView(BaseModel):
    """Per-firm inventory row for one product."""

    product_id: UUID
    product_name: str
    category: str | None
    qty_base: int
    qty_display: str
    reorder_level_base: int
    low_stock: bool


class StockMovementView(BaseModel):
    """One recorded stock change."""

    id: UUID
    transaction_id: UUID | None
    txn_no: str | None
    reason: str
    qty_base_signed: int
    qty_display: str
    created_at: datetime


class ProductPriceView(BaseModel):
    """Recorded price on a transaction line, not an inferred current price."""

    transaction_id: UUID
    txn_no: str
    kind: str
    status: str
    party_name: str | None
    entered_qty: str
    entered_unit: str
    rate_paise: int
    rate_unit: str
    confirmed_at: datetime


class ProductDetailView(BaseModel):
    """Product information and firm-scoped stock and transaction history."""

    id: UUID
    firm_name: str
    name: str
    category: str | None
    display_unit: str
    is_loose: bool
    is_active: bool
    qty_base: int
    qty_display: str
    reorder_level_base: int
    reorder_level_display: str
    reference_purchase_paise: int | None = None
    reference_sale_paise: int | None = None
    reference_price_unit: str | None = None
    reference_price_source: str | None = None
    movements: list[StockMovementView]
    movements_truncated: bool
    prices: list[ProductPriceView]
    prices_truncated: bool


class DashboardView(BaseModel):
    """Firm activity for a local calendar day and current business position."""

    firm_id: UUID
    firm_name: str
    date: date
    sales_paise: int
    purchases_paise: int
    received_paise: int
    paid_paise: int
    receivable_paise: int
    payable_paise: int
    product_count: int
    low_stock_count: int
    recent_transactions: list[TransactionSummary]


class OpeningBalanceRequest(BaseModel):
    """Record an opening balance for a party in a firm."""

    party_id: UUID
    amount_paise_signed: int
    note: str | None = None


class StockAdjustmentRequest(BaseModel):
    """Record a manual stock adjustment (IN or OUT)."""

    product_id: UUID
    quantity: str = Field(pattern=r"^(?:\d{1,15}(?:\.\d{1,4})?|\.\d{1,4})$")
    unit: str = Field(min_length=1, max_length=20)
    direction: str = Field(pattern="^(IN|OUT)$")
    reason: str = Field(min_length=1, max_length=200)
    client_request_id: UUID | None = None
    acknowledge_negative: bool = False

    @field_validator("unit", "reason")
    @classmethod
    def strip_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value


class ReverseRequest(BaseModel):
    """Reverse a posted transaction."""

    reason: str = Field(min_length=1, max_length=200)
