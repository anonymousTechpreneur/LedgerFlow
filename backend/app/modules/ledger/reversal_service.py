"""Transaction reversal service (append-only undo with audit)."""

from __future__ import annotations

import uuid
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.errors import DomainError, NotFoundError
from app.db.locks import acquire_firm_stock_lock
from app.db.models import Firm, LedgerEntry, StockMovement, Transaction
from app.domain.ledger_rules import EntryType, Posting, reversal_postings
from app.modules.catalogue.service import CatalogueService
from app.modules.ledger.read_service import LedgerReadService
from app.modules.ledger.repository import LedgerRepository
from app.modules.ledger.schemas import TransactionView
from app.modules.observability.audit import AuditService


class ReversalService:
    """Reverses a POSTED transaction idempotently."""

    def __init__(
        self,
        db: Session,
        clock: Clock,
        catalogue: CatalogueService,
    ) -> None:
        self._db = db
        self._repo = LedgerRepository(db)
        self._clock = clock
        self._audit = AuditService(db)
        self._read = LedgerReadService(db, catalogue, clock)

    def reverse_transaction(
        self,
        business_id: UUID,
        actor_user_id: UUID | None,
        txn_id: UUID,
        reason: str,
    ) -> TransactionView:
        """Reverse a POSTED transaction and negate its ledger and stock entries."""
        orig = self._repo.get_transaction(business_id, txn_id, for_update=True)
        if orig is None:
            raise NotFoundError("Transaction not found.")

        idemp_key = f"reverse:{orig.id}"
        existing_rev = self._repo.get_by_idempotency_key(orig.firm_id, idemp_key)
        if existing_rev is not None:
            return self._read.get_transaction(business_id, existing_rev.id)

        if orig.kind == "REVERSAL":
            raise DomainError("CANNOT_REVERSE_REVERSAL", "Cannot reverse a reversal transaction.")
        if orig.status == "REVERSED":
            rev = self._repo.get_reversal_for(orig.id)
            if rev is not None:
                return self._read.get_transaction(business_id, rev.id)

        firm = self._db.get(Firm, orig.firm_id)
        if firm is None:
            raise NotFoundError("Firm not found.")

        acquire_firm_stock_lock(self._db, orig.firm_id)
        now = self._clock.now_utc()
        txn_no = self._repo.next_txn_number(orig.firm_id, firm.short_code)
        rev_txn = Transaction(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            firm_id=orig.firm_id,
            party_id=orig.party_id,
            kind="REVERSAL",
            txn_no=txn_no,
            status="POSTED",
            total_paise=orig.total_paise,
            reverses_txn_id=orig.id,
            idempotency_key=idemp_key,
            note=reason,
            confirmed_at=now,
            created_by_user=actor_user_id,
        )
        self._db.add(rev_txn)
        self._db.flush()

        orig_entries = self._repo.get_ledger_entries_for_txn(orig.id)
        if orig.party_id is not None and orig_entries:
            postings = [
                Posting(entry_type=EntryType(e.entry_type), amount_signed=e.amount_signed)
                for e in orig_entries
            ]
            for rev_post in reversal_postings(postings):
                self._db.add(
                    LedgerEntry(
                        id=uuid.uuid4(),
                        created_at=now,
                        business_id=business_id,
                        firm_id=orig.firm_id,
                        party_id=orig.party_id,
                        transaction_id=rev_txn.id,
                        entry_type=rev_post.entry_type.value,
                        amount_signed=rev_post.amount_signed,
                    )
                )

        for sm in self._repo.get_stock_movements_for_txn(orig.id):
            self._db.add(
                StockMovement(
                    id=uuid.uuid4(),
                    created_at=now,
                    business_id=business_id,
                    firm_id=orig.firm_id,
                    product_id=sm.product_id,
                    transaction_id=rev_txn.id,
                    qty_base_signed=-sm.qty_base_signed,
                    reason="REVERSAL",
                )
            )

        orig.status = "REVERSED"
        self._audit.append(
            business_id=business_id,
            actor_user_id=actor_user_id,
            action="transaction.reversed",
            entity_type="transaction",
            entity_id=str(orig.id),
            data={"reversal_txn_id": str(rev_txn.id), "reason": reason},
            now=now,
        )
        self._db.commit()
        return self._read.get_transaction(business_id, rev_txn.id)
