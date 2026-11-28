"""Atomic commit service: converts READY draft sessions into posted ledger/stock records."""

from __future__ import annotations

import uuid
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import DraftNotReadyError, NeedsAckError, NotFoundError, VersionConflictError
from app.db.locks import acquire_firm_stock_lock
from app.db.models import (
    DraftSession,
    Firm,
    LedgerEntry,
    Party,
    PaymentPartRow,
    StockMovement,
    Transaction,
    TransactionLine,
)
from app.domain.draft import Draft
from app.domain.issues import Severity
from app.domain.ledger_rules import ledger_postings
from app.domain.stock_rules import stock_deltas
from app.domain.units import resolve_unit
from app.domain.validation import ValidationContext, evaluate
from app.modules.catalogue.service import CatalogueService
from app.modules.ledger.read_service import LedgerReadService
from app.modules.ledger.repository import LedgerRepository
from app.modules.ledger.schemas import TransactionView
from app.modules.observability.audit import AuditService


class CommitService:
    """Commits draft sessions atomically with idempotency, row locks, and audit."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        clock: Clock,
        catalogue: CatalogueService,
    ) -> None:
        self._db = db
        self._repo = LedgerRepository(db)
        self._settings = settings
        self._clock = clock
        self._catalogue = catalogue
        self._audit = AuditService(db)
        self._read = LedgerReadService(db, catalogue, clock)

    def commit_session(
        self,
        business_id: UUID,
        actor_user_id: UUID | None,
        session_id: UUID,
        expected_version: int,
        acknowledged_warnings: list[str] | None = None,
        provided_idempotency_key: str | None = None,
    ) -> TransactionView:
        """Commit a READY draft session in a single database transaction."""
        sess = self._db.get(DraftSession, session_id, with_for_update=True)
        if sess is None or sess.business_id != business_id:
            raise NotFoundError("Draft session not found.")

        if sess.status == "COMMITTED" and sess.committed_txn_id is not None:
            return self._read.get_transaction(business_id, sess.committed_txn_id)

        if sess.version != expected_version:
            raise VersionConflictError({"id": str(sess.id), "version": sess.version, "status": sess.status})

        key = provided_idempotency_key or f"session:{sess.id}:v{sess.version}"
        existing = self._repo.get_by_idempotency_key(sess.firm_id, key)
        if existing is not None:
            return self._read.get_transaction(business_id, existing.id)

        acquire_firm_stock_lock(self._db, sess.firm_id)

        draft = Draft.model_validate(sess.draft)
        products = self._catalogue.load_product_infos(business_id)
        stock_base = self._repo.get_firm_stock_map(business_id, sess.firm_id)
        ack_set = frozenset(acknowledged_warnings or [])
        ev = evaluate(
            draft,
            ValidationContext(
                products=products,
                party_exists=lambda pid: self._catalogue.party_exists(business_id, pid),
                stock_base=stock_base,
                acknowledged=ack_set,
                allow_negative_with_ack=self._settings.ALLOW_NEGATIVE_STOCK_WITH_ACK,
            ),
        )
        blocking = [i for i in ev.issues if i.severity == Severity.BLOCKING]
        if blocking:
            raise DraftNotReadyError([i.model_dump(mode="json") for i in blocking])

        warnings = [i for i in ev.issues if i.severity == Severity.WARNING]
        if warnings:
            raise NeedsAckError([i.model_dump(mode="json") for i in warnings])

        firm = self._db.get(Firm, sess.firm_id)
        assert firm is not None
        txn_no = self._repo.next_txn_number(sess.firm_id, firm.short_code)
        now = self._clock.now_utc()
        total_paise = ev.computed.total_paise or 0

        txn = Transaction(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            firm_id=sess.firm_id,
            party_id=draft.party.id,
            kind=draft.kind.value,
            txn_no=txn_no,
            status="POSTED",
            total_paise=total_paise,
            session_id=sess.id,
            idempotency_key=key,
            note=draft.note,
            confirmed_at=now,
            created_by_user=actor_user_id,
        )
        self._db.add(txn)
        self._db.flush()

        stock_line_tuples: list[tuple[UUID, int]] = []
        for idx, (line, comp) in enumerate(zip(draft.lines, ev.computed.lines, strict=True), start=1):
            assert line.product.id is not None
            assert comp.qty_base is not None
            assert comp.amount_paise is not None
            assert line.rate_paise is not None
            pinfo = products[line.product.id]
            res_u = resolve_unit(line.unit or pinfo.units.display_unit, pinfo.units)
            rate_u = resolve_unit(line.rate_unit or res_u.code, pinfo.units)
            self._db.add(
                TransactionLine(
                    id=uuid.uuid4(),
                    created_at=now,
                    transaction_id=txn.id,
                    line_no=idx,
                    product_id=line.product.id,
                    entered_qty=Decimal(line.quantity or "0"),
                    entered_unit=res_u.code,
                    qty_base=comp.qty_base,
                    rate_paise=line.rate_paise,
                    rate_unit=rate_u.code,
                    amount_paise=comp.amount_paise,
                )
            )
            stock_line_tuples.append((line.product.id, comp.qty_base))

        for part in ev.computed.payments:
            self._db.add(
                PaymentPartRow(
                    id=uuid.uuid4(),
                    created_at=now,
                    transaction_id=txn.id,
                    mode=part.mode.value,
                    amount_paise=part.amount_paise or 0,
                )
            )

        if draft.party.id is not None:
            for post in ledger_postings(draft.kind, total_paise, ev.computed.payments):
                self._db.add(
                    LedgerEntry(
                        id=uuid.uuid4(),
                        created_at=now,
                        business_id=business_id,
                        firm_id=sess.firm_id,
                        party_id=draft.party.id,
                        transaction_id=txn.id,
                        entry_type=post.entry_type.value,
                        amount_signed=post.amount_signed,
                    )
                )

        for delta in stock_deltas(draft.kind, stock_line_tuples):
            self._db.add(
                StockMovement(
                    id=uuid.uuid4(),
                    created_at=now,
                    business_id=business_id,
                    firm_id=sess.firm_id,
                    product_id=delta.product_id,
                    transaction_id=txn.id,
                    qty_base_signed=delta.qty_base_signed,
                    reason=draft.kind.value,
                )
            )

        self._learn_aliases(business_id, draft, actor_user_id, now)

        sess.status = "COMMITTED"
        sess.committed_txn_id = txn.id
        sess.version += 1
        sess.updated_at = now

        self._audit.append(
            business_id=business_id,
            actor_user_id=actor_user_id,
            action="transaction.committed",
            entity_type="transaction",
            entity_id=str(txn.id),
            data={"txn_no": txn_no, "kind": draft.kind.value, "total_paise": total_paise},
            now=now,
        )
        self._db.commit()
        return self._read.get_transaction(business_id, txn.id)

    def _learn_aliases(self, business_id: UUID, draft: Draft, actor: UUID | None, now: object) -> None:
        if draft.party.remember_alias and draft.party.id and draft.party.mention:
            party = self._db.get(Party, draft.party.id)
            if party is not None and draft.party.mention not in party.aliases:
                party.aliases = [*party.aliases, draft.party.mention]
                self._catalogue._cache.bump_version(business_id)
        for line in draft.lines:
            if line.product.remember_alias and line.product.id and line.product.mention:
                self._catalogue.add_product_alias(business_id, line.product.id, line.product.mention)
