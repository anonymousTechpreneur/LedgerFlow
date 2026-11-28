"""Ledger repository for transactions, ledger entries, stock movements, and balances."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    FirmCounter,
    LedgerEntry,
    Party,
    PaymentPartRow,
    Product,
    StockMovement,
    Transaction,
    TransactionLine,
)


class LedgerRepository:
    """Data access for committed transactions, ledger entries, and stock movements."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_by_idempotency_key(self, firm_id: UUID, key: str) -> Transaction | None:
        """Find existing transaction by (firm_id, idempotency_key)."""
        return self._db.scalar(
            select(Transaction).where(
                Transaction.firm_id == firm_id, Transaction.idempotency_key == key
            )
        )

    def get_transaction(
        self, business_id: UUID, txn_id: UUID, for_update: bool = False
    ) -> Transaction | None:
        """Fetch transaction scoped to business_id."""
        stmt = select(Transaction).where(
            Transaction.id == txn_id, Transaction.business_id == business_id
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self._db.scalar(stmt)

    def next_txn_number(self, firm_id: UUID, short_code: str) -> str:
        """Increment FirmCounter under row lock and return formatted txn_no."""
        counter = self._db.scalar(
            select(FirmCounter).where(FirmCounter.firm_id == firm_id).with_for_update()
        )
        if counter is None:
            counter = FirmCounter(firm_id=firm_id, last_txn_no=0)
            self._db.add(counter)
            self._db.flush()
        counter.last_txn_no += 1
        return f"{short_code}-{counter.last_txn_no:06d}"

    def get_firm_stock_map(self, business_id: UUID, firm_id: UUID) -> dict[UUID, int]:
        """Return current base-unit stock per product for a firm."""
        rows = self._db.execute(
            select(StockMovement.product_id, func.coalesce(func.sum(StockMovement.qty_base_signed), 0))
            .where(StockMovement.business_id == business_id, StockMovement.firm_id == firm_id)
            .group_by(StockMovement.product_id)
        ).all()
        return {r[0]: int(r[1]) for r in rows}

    def get_party_balance(self, business_id: UUID, firm_id: UUID, party_id: UUID) -> int:
        """Return signed paise balance for (firm, party)."""
        val = self._db.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_signed), 0)).where(
                LedgerEntry.business_id == business_id,
                LedgerEntry.firm_id == firm_id,
                LedgerEntry.party_id == party_id,
            )
        )
        return int(val or 0)

    def list_transactions(
        self,
        business_id: UUID,
        firm_id: UUID,
        q: str | None = None,
        kind: str | None = None,
        party_id: UUID | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        limit: int = 50,
    ) -> list[Transaction]:
        """List transactions for a firm with optional filters."""
        stmt = select(Transaction).where(
            Transaction.business_id == business_id,
            Transaction.firm_id == firm_id,
        )
        if kind:
            stmt = stmt.where(Transaction.kind == kind)
        if party_id:
            stmt = stmt.where(Transaction.party_id == party_id)
        if from_dt:
            stmt = stmt.where(Transaction.confirmed_at >= from_dt)
        if to_dt:
            stmt = stmt.where(Transaction.confirmed_at <= to_dt)
        if q:
            like = f"%{q}%"
            party_ids = select(Party.id).where(
                Party.business_id == business_id, Party.name.ilike(like)
            )
            prod_txn_ids = (
                select(TransactionLine.transaction_id)
                .join(Product, Product.id == TransactionLine.product_id)
                .where(Product.business_id == business_id, Product.name.ilike(like))
            )
            stmt = stmt.where(
                or_(
                    Transaction.txn_no.ilike(like),
                    Transaction.note.ilike(like),
                    Transaction.party_id.in_(party_ids),
                    Transaction.id.in_(prod_txn_ids),
                )
            )
        return list(
            self._db.scalars(
                stmt.order_by(Transaction.confirmed_at.desc()).limit(min(limit, 200))
            ).all()
        )

    def get_lines(self, txn_id: UUID) -> list[TransactionLine]:
        """Get ordered lines for a transaction."""
        return list(
            self._db.scalars(
                select(TransactionLine)
                .where(TransactionLine.transaction_id == txn_id)
                .order_by(TransactionLine.line_no.asc())
            ).all()
        )

    def get_payments(self, txn_id: UUID) -> list[PaymentPartRow]:
        """Get payment parts for a transaction."""
        return list(
            self._db.scalars(
                select(PaymentPartRow).where(PaymentPartRow.transaction_id == txn_id)
            ).all()
        )

    def get_ledger_entries_for_txn(self, txn_id: UUID) -> list[LedgerEntry]:
        """Get ledger entries posted by a transaction."""
        return list(
            self._db.scalars(
                select(LedgerEntry).where(LedgerEntry.transaction_id == txn_id)
            ).all()
        )

    def get_stock_movements_for_txn(self, txn_id: UUID) -> list[StockMovement]:
        """Get stock movements posted by a transaction."""
        return list(
            self._db.scalars(
                select(StockMovement).where(StockMovement.transaction_id == txn_id)
            ).all()
        )

    def get_reversal_for(self, txn_id: UUID) -> Transaction | None:
        """Return the reversal transaction for txn_id if one exists."""
        return self._db.scalar(
            select(Transaction).where(Transaction.reverses_txn_id == txn_id)
        )
