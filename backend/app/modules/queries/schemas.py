"""Pydantic response schemas for query results."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import BaseModel


class PartyBalanceRow(BaseModel):
    party_id: UUID
    party_name: str
    locality: str | None
    balance_paise: int  # positive = we owe them (supplier), negative = they owe us (customer)


class PartyStatementRow(BaseModel):
    txn_no: str
    txn_date: str
    kind: str
    amount_paise: int
    running_balance_paise: int
    notes: str | None


class StockRow(BaseModel):
    product_id: UUID
    product_name: str
    unit: str
    quantity_base: int  # in base unit (g, ml, pcs)
    quantity_display: str  # formatted for display


class LowStockRow(BaseModel):
    product_id: UUID
    product_name: str
    unit: str
    quantity_base: int
    threshold_base: int


class SalesSummaryRow(BaseModel):
    date: str
    total_amount_paise: int
    txn_count: int


class PurchaseSummaryRow(BaseModel):
    date: str
    total_amount_paise: int
    txn_count: int


class TopDebtorRow(BaseModel):
    party_id: UUID
    party_name: str
    locality: str | None
    balance_paise: int  # negative = customer owes us


class SupplierDueRow(BaseModel):
    party_id: UUID
    party_name: str
    locality: str | None
    balance_paise: int  # positive = we owe supplier


class TxnSearchRow(BaseModel):
    txn_id: UUID
    txn_no: str
    txn_date: str
    kind: str
    party_name: str | None
    amount_paise: int
    notes: str | None


class QueryResult(BaseModel):
    """Generic query result container."""

    template: str | None = None
    rows: list[dict[str, Any]]
    total: int
    truncated: bool = False
    meta: dict[str, Any] = {}
