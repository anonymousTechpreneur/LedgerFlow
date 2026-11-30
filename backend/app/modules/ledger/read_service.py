"""Read service for balances, statements, inventory, transactions, opening balances, and stock adjustments."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.core.clock import Clock
from app.core.errors import DomainError, NeedsAckError, NotFoundError
from app.db.locks import acquire_firm_stock_lock
from app.db.models import (
    AuditLog,
    Firm,
    LedgerEntry,
    Party,
    PaymentPartRow,
    Product,
    StockMovement,
    Transaction,
    TransactionLine,
)
from app.domain.draft import PaymentPart
from app.domain.units import format_quantity, resolve_unit, to_base
from app.modules.catalogue.service import CatalogueService
from app.modules.ledger.repository import LedgerRepository
from app.modules.ledger.schemas import (
    DashboardView,
    OpeningBalanceRequest,
    PartyBalanceView,
    PartyStatementView,
    ProductDetailView,
    ProductPriceView,
    StatementEntryView,
    StockAdjustmentRequest,
    StockMovementView,
    StockRowView,
    TransactionLineView,
    TransactionSummary,
    TransactionView,
)
from app.modules.observability.audit import AuditService


class LedgerReadService:
    """Queries and manual opening/adjustment commands for ledger and inventory."""

    def __init__(
        self,
        db: Session,
        catalogue: CatalogueService,
        clock: Clock,
        allow_negative_with_ack: bool = True,
    ) -> None:
        self._db = db
        self._repo = LedgerRepository(db)
        self._catalogue = catalogue
        self._clock = clock
        self._allow_negative_with_ack = allow_negative_with_ack
        self._audit = AuditService(db)

    def get_dashboard(
        self, business_id: UUID, firm_id: UUID, day: date | None = None,
    ) -> DashboardView:
        """Summarize posted activity by local day, including reversals on their posting date."""
        firm = self._catalogue.get_firm(business_id, firm_id)
        day = day or self._clock.today_local()
        if not date(1900, 1, 1) <= day <= date(9998, 12, 31):
            raise DomainError("INVALID_DATE", "The dashboard date must be between 1900 and 9998.")
        tz = self._clock.to_local(self._clock.now_utc()).tzinfo
        start = datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
        original = aliased(Transaction)
        events = self._db.execute(
            select(Transaction, original)
            .outerjoin(
                original,
                (Transaction.reverses_txn_id == original.id)
                & (original.business_id == business_id)
                & (original.firm_id == firm_id),
            )
            .where(
                Transaction.business_id == business_id,
                Transaction.firm_id == firm_id,
                Transaction.confirmed_at >= start,
                Transaction.confirmed_at < end,
                Transaction.status.in_(("POSTED", "REVERSED")),
            )
        ).all()
        source_ids = {
            (orig if txn.kind == "REVERSAL" else txn).id
            for txn, orig in events
            if txn.kind != "REVERSAL" or orig is not None
        }
        payments: dict[UUID, int] = {}
        if source_ids:
            payment_rows = self._db.execute(
                select(PaymentPartRow.transaction_id, func.sum(PaymentPartRow.amount_paise))
                .where(
                    PaymentPartRow.transaction_id.in_(source_ids),
                    PaymentPartRow.mode.in_(("CASH", "DIGITAL")),
                )
                .group_by(PaymentPartRow.transaction_id)
            ).all()
            payments = {row[0]: int(row[1]) for row in payment_rows}

        sales = purchases = received = paid = 0
        for txn, orig in events:
            source = orig if txn.kind == "REVERSAL" else txn
            if source is None:
                raise DomainError(
                    "INVALID_REVERSAL", "A reversal has no original transaction in this firm.",
                )
            sign = -1 if txn.kind == "REVERSAL" else 1
            if source.kind in ("SALE", "SALE_RETURN"):
                effect = sign * (-1 if source.kind == "SALE_RETURN" else 1)
                sales += effect * source.total_paise
                received += effect * payments.get(source.id, 0)
            elif source.kind in ("PURCHASE", "PURCHASE_RETURN"):
                effect = sign * (-1 if source.kind == "PURCHASE_RETURN" else 1)
                purchases += effect * source.total_paise
                paid += effect * payments.get(source.id, 0)
            elif source.kind == "RECEIPT":
                received += sign * source.total_paise
            elif source.kind == "PAYMENT":
                paid += sign * source.total_paise

        balances = self._db.scalars(
            select(func.sum(LedgerEntry.amount_signed))
            .where(LedgerEntry.business_id == business_id, LedgerEntry.firm_id == firm_id)
            .group_by(LedgerEntry.party_id)
        ).all()
        stock = self.list_inventory(business_id, firm_id)
        return DashboardView(
            firm_id=firm_id,
            firm_name=firm.name,
            date=day,
            sales_paise=sales,
            purchases_paise=purchases,
            received_paise=received,
            paid_paise=paid,
            receivable_paise=sum(max(balance, 0) for balance in balances),
            payable_paise=sum(max(-balance, 0) for balance in balances),
            product_count=len(stock),
            low_stock_count=sum(row.low_stock for row in stock),
            recent_transactions=self.list_transactions(business_id, firm_id, limit=5),
        )

    def get_product_detail(
        self, business_id: UUID, firm_id: UUID, product_id: UUID,
    ) -> ProductDetailView:
        """Return stock movements and recorded transaction prices for a product."""
        firm = self._catalogue.get_firm(business_id, firm_id)
        product = self._db.scalar(
            select(Product).where(Product.id == product_id, Product.business_id == business_id)
        )
        if product is None:
            raise NotFoundError("Product not found.")

        pinfo = self._catalogue.load_product_infos(business_id).get(product_id)
        base_unit = {"MASS": "g", "VOLUME": "ml", "COUNT": "piece"}[product.dimension]

        def display(quantity: int) -> str:
            return format_quantity(quantity, pinfo.units) if pinfo else f"{quantity} {base_unit}"

        quantity = self._db.scalar(
            select(func.coalesce(func.sum(StockMovement.qty_base_signed), 0)).where(
                StockMovement.business_id == business_id,
                StockMovement.firm_id == firm_id,
                StockMovement.product_id == product_id,
            )
        )
        movements = self._db.execute(
            select(StockMovement, Transaction.txn_no)
            .outerjoin(
                Transaction,
                (StockMovement.transaction_id == Transaction.id)
                & (Transaction.business_id == business_id)
                & (Transaction.firm_id == firm_id),
            )
            .where(
                StockMovement.business_id == business_id,
                StockMovement.firm_id == firm_id,
                StockMovement.product_id == product_id,
            )
            .order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
            .limit(101)
        ).all()
        prices = self._db.execute(
            select(TransactionLine, Transaction, Party.name)
            .join(Transaction, TransactionLine.transaction_id == Transaction.id)
            .outerjoin(
                Party, (Party.id == Transaction.party_id) & (Party.business_id == business_id),
            )
            .where(
                Transaction.business_id == business_id,
                Transaction.firm_id == firm_id,
                TransactionLine.product_id == product_id,
                Transaction.kind.in_(("SALE", "PURCHASE")),
            )
            .order_by(
                Transaction.confirmed_at.desc(), Transaction.id.desc(), TransactionLine.line_no,
            )
            .limit(101)
        ).all()
        qty = int(quantity or 0)
        return ProductDetailView(
            id=product.id, firm_name=firm.name, name=product.name, category=product.category,
            display_unit=product.display_unit, is_loose=product.is_loose,
            is_active=product.is_active,
            qty_base=qty, qty_display=display(qty), reorder_level_base=product.reorder_level_base,
            reorder_level_display=display(product.reorder_level_base),
            reference_purchase_paise=product.reference_purchase_paise,
            reference_sale_paise=product.reference_sale_paise,
            reference_price_unit=product.reference_price_unit,
            reference_price_source=product.reference_price_source,
            movements=[
                StockMovementView(
                    id=movement.id, transaction_id=movement.transaction_id, txn_no=txn_no,
                    reason=movement.reason, qty_base_signed=movement.qty_base_signed,
                    qty_display=display(movement.qty_base_signed), created_at=movement.created_at,
                )
                for movement, txn_no in movements[:100]
            ],
            movements_truncated=len(movements) > 100,
            prices=[
                ProductPriceView(
                    transaction_id=txn.id, txn_no=txn.txn_no, kind=txn.kind, status=txn.status,
                    party_name=party_name, entered_qty=str(line.entered_qty),
                    entered_unit=line.entered_unit, rate_paise=line.rate_paise,
                    rate_unit=line.rate_unit, confirmed_at=txn.confirmed_at,
                )
                for line, txn, party_name in prices[:100]
            ],
            prices_truncated=len(prices) > 100,
        )

    def get_transaction(self, business_id: UUID, txn_id: UUID) -> TransactionView:
        """Fetch full transaction detail."""
        txn = self._repo.get_transaction(business_id, txn_id)
        if txn is None:
            raise NotFoundError("Transaction not found.")
        party = self._db.get(Party, txn.party_id) if txn.party_id else None
        products = self._catalogue.load_product_infos(business_id)
        lines = self._repo.get_lines(txn.id)
        payments = self._repo.get_payments(txn.id)
        rev = self._repo.get_reversal_for(txn.id)

        line_views = []
        for ln in lines:
            pinfo = products.get(ln.product_id)
            qty_disp = format_quantity(ln.qty_base, pinfo.units) if pinfo else f"{ln.qty_base}"
            line_views.append(
                TransactionLineView(
                    line_no=ln.line_no,
                    product_id=ln.product_id,
                    product_name=pinfo.name if pinfo else str(ln.product_id),
                    entered_qty=str(ln.entered_qty),
                    entered_unit=ln.entered_unit,
                    qty_base=ln.qty_base,
                    qty_display=qty_disp,
                    rate_paise=ln.rate_paise,
                    rate_unit=ln.rate_unit,
                    amount_paise=ln.amount_paise,
                )
            )

        return TransactionView(
            id=txn.id,
            firm_id=txn.firm_id,
            party_id=txn.party_id,
            party_name=party.name if party else None,
            kind=txn.kind,
            txn_no=txn.txn_no,
            status=txn.status,
            total_paise=txn.total_paise,
            reverses_txn_id=txn.reverses_txn_id,
            reversed_by_txn_id=rev.id if rev else None,
            note=txn.note,
            confirmed_at=txn.confirmed_at,
            lines=line_views,
            payments=[PaymentPart(mode=p.mode, amount_paise=p.amount_paise) for p in payments],
        )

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
    ) -> list[TransactionSummary]:
        """List transactions for a firm."""
        self._catalogue.get_firm(business_id, firm_id)
        txns = self._repo.list_transactions(
            business_id, firm_id, q=q, kind=kind, party_id=party_id, from_dt=from_dt, to_dt=to_dt, limit=limit
        )
        party_ids = {t.party_id for t in txns if t.party_id is not None}
        parties: dict[UUID, str] = {}
        if party_ids:
            for p in self._db.scalars(select(Party).where(Party.id.in_(party_ids))).all():
                parties[p.id] = p.name
        return [
            TransactionSummary(
                id=t.id,
                firm_id=t.firm_id,
                party_id=t.party_id,
                party_name=parties.get(t.party_id) if t.party_id else None,
                kind=t.kind,
                txn_no=t.txn_no,
                status=t.status,
                total_paise=t.total_paise,
                confirmed_at=t.confirmed_at,
            )
            for t in txns
        ]

    def list_balances(
        self,
        business_id: UUID,
        firm_id: UUID,
        kind: str | None = None,
        q: str | None = None,
        sort: str = "due",
    ) -> list[PartyBalanceView]:
        """Return per-firm balances for all active parties."""
        self._catalogue.get_firm(business_id, firm_id)
        stmt = select(Party).where(Party.business_id == business_id, Party.is_active.is_(True))
        if kind:
            stmt = stmt.where(Party.kind == kind)
        if q:
            stmt = stmt.where(Party.name.ilike(f"%{q}%"))
        parties = self._db.scalars(stmt).all()

        agg_rows = self._db.execute(
            select(
                LedgerEntry.party_id,
                func.coalesce(func.sum(LedgerEntry.amount_signed), 0),
                func.max(LedgerEntry.created_at),
            )
            .where(LedgerEntry.business_id == business_id, LedgerEntry.firm_id == firm_id)
            .group_by(LedgerEntry.party_id)
        ).all()
        agg_map = {r[0]: (int(r[1]), r[2]) for r in agg_rows}

        views = [
            PartyBalanceView(
                party_id=p.id,
                party_name=p.name,
                party_kind=p.kind,
                locality=p.locality,
                balance_paise=agg_map.get(p.id, (0, None))[0],
                last_activity_at=agg_map.get(p.id, (0, None))[1],
            )
            for p in parties
        ]
        if sort == "due":
            views.sort(key=lambda v: (-v.balance_paise, v.party_name))
        else:
            views.sort(key=lambda v: v.party_name)
        return views

    def get_statement(
        self,
        business_id: UUID,
        firm_id: UUID,
        party_id: UUID,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> PartyStatementView:
        """Return party ledger statement with opening, entries, and closing balance."""
        self._catalogue.get_firm(business_id, firm_id)
        party = self._db.scalar(
            select(Party).where(Party.id == party_id, Party.business_id == business_id)
        )
        if party is None:
            raise NotFoundError("Party not found.")

        rows = self._db.execute(
            select(LedgerEntry, Transaction)
            .join(Transaction, Transaction.id == LedgerEntry.transaction_id)
            .where(
                LedgerEntry.business_id == business_id,
                LedgerEntry.firm_id == firm_id,
                LedgerEntry.party_id == party_id,
            )
            .order_by(Transaction.confirmed_at.asc(), LedgerEntry.created_at.asc())
        ).all()

        opening = 0
        running = 0
        entries: list[StatementEntryView] = []
        for le, txn in rows:
            if from_dt and txn.confirmed_at < from_dt:
                opening += le.amount_signed
                running += le.amount_signed
                continue
            if to_dt and txn.confirmed_at > to_dt:
                continue
            running += le.amount_signed
            entries.append(
                StatementEntryView(
                    transaction_id=txn.id,
                    txn_no=txn.txn_no,
                    kind=txn.kind,
                    entry_type=le.entry_type,
                    amount_signed=le.amount_signed,
                    running_balance_paise=running,
                    confirmed_at=txn.confirmed_at,
                )
            )

        return PartyStatementView(
            firm_id=firm_id,
            party_id=party.id,
            party_name=party.name,
            opening_paise=opening,
            closing_paise=running,
            entries=entries,
        )

    def list_inventory(
        self,
        business_id: UUID,
        firm_id: UUID,
        q: str | None = None,
        low_only: bool = False,
    ) -> list[StockRowView]:
        """List per-firm inventory with pack-level display formatting."""
        self._catalogue.get_firm(business_id, firm_id)
        stmt = select(Product).where(Product.business_id == business_id, Product.is_active.is_(True))
        if q:
            stmt = stmt.where(Product.name.ilike(f"%{q}%"))
        prods = self._db.scalars(stmt.order_by(Product.name)).all()
        pinfos = self._catalogue.load_product_infos(business_id)
        stock_map = self._repo.get_firm_stock_map(business_id, firm_id)

        rows: list[StockRowView] = []
        for pr in prods:
            qty = stock_map.get(pr.id, 0)
            is_low = qty <= pr.reorder_level_base
            if low_only and not is_low:
                continue
            pinfo = pinfos.get(pr.id)
            qty_disp = format_quantity(qty, pinfo.units) if pinfo else str(qty)
            rows.append(
                StockRowView(
                    product_id=pr.id,
                    product_name=pr.name,
                    category=pr.category,
                    qty_base=qty,
                    qty_display=qty_disp,
                    reorder_level_base=pr.reorder_level_base,
                    low_stock=is_low,
                )
            )
        return rows

    def record_opening_balance(
        self,
        business_id: UUID,
        firm_id: UUID,
        actor_user_id: UUID | None,
        req: OpeningBalanceRequest,
    ) -> TransactionView:
        """Post an OPENING balance transaction for a party."""
        firm = self._db.get(Firm, firm_id)
        if firm is None or firm.business_id != business_id:
            raise NotFoundError("Firm not found.")
        if not self._catalogue.party_exists(business_id, req.party_id):
            raise NotFoundError("Party not found.")

        now = self._clock.now_utc()
        txn_no = self._repo.next_txn_number(firm_id, firm.short_code)
        txn = Transaction(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            firm_id=firm_id,
            party_id=req.party_id,
            kind="OPENING",
            txn_no=txn_no,
            status="POSTED",
            total_paise=abs(req.amount_paise_signed),
            idempotency_key=f"opening:{uuid.uuid4()}",
            note=req.note,
            confirmed_at=now,
            created_by_user=actor_user_id,
        )
        self._db.add(txn)
        self._db.flush()
        self._db.add(
            LedgerEntry(
                id=uuid.uuid4(),
                created_at=now,
                business_id=business_id,
                firm_id=firm_id,
                party_id=req.party_id,
                transaction_id=txn.id,
                entry_type="OPENING",
                amount_signed=req.amount_paise_signed,
            )
        )
        self._audit.append(
            business_id, actor_user_id, "opening_balance.recorded", "transaction", str(txn.id),
            {"party_id": str(req.party_id), "amount_signed": req.amount_paise_signed}, now,
        )
        self._db.commit()
        return self.get_transaction(business_id, txn.id)

    def record_stock_adjustment(
        self,
        business_id: UUID,
        firm_id: UUID,
        actor_user_id: UUID | None,
        req: StockAdjustmentRequest,
    ) -> TransactionView:
        """Post a manual stock adjustment transaction."""
        firm = self._db.get(Firm, firm_id)
        if firm is None or firm.business_id != business_id:
            raise NotFoundError("Firm not found.")
        request_hash = hashlib.sha256(json.dumps({
            "product_id": str(req.product_id), "quantity": req.quantity, "unit": req.unit,
            "direction": req.direction, "reason": req.reason,
        }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        key = f"adj:{req.client_request_id or uuid.uuid4()}"
        acquire_firm_stock_lock(self._db, firm_id)
        existing = self._repo.get_by_idempotency_key(firm_id, key)
        if existing is not None:
            audit = self._db.scalar(
                select(AuditLog).where(
                    AuditLog.business_id == business_id,
                    AuditLog.action == "stock.adjusted",
                    AuditLog.entity_id == str(existing.id),
                )
            )
            if audit is None or audit.data.get("request_hash") != request_hash:
                raise DomainError(
                    "IDEMPOTENCY_CONFLICT",
                    "This request ID was already used for a different stock adjustment.",
                )
            return self.get_transaction(business_id, existing.id)
        pinfos = self._catalogue.load_product_infos(business_id)
        pinfo = pinfos.get(req.product_id)
        if pinfo is None:
            raise NotFoundError("Product not found.")

        resolved = resolve_unit(req.unit, pinfo.units)
        qty_base = to_base(Decimal(req.quantity), resolved)
        if qty_base > 2**63 - 1:
            raise DomainError("QUANTITY_TOO_LARGE", "Quantity exceeds the supported stock limit.")
        signed_qty = qty_base if req.direction == "IN" else -qty_base
        current = self._repo.get_firm_stock_map(business_id, firm_id).get(req.product_id, 0)
        if current + signed_qty < 0:
            if not self._allow_negative_with_ack:
                raise DomainError("NEGATIVE_STOCK", "This adjustment would make stock negative.")
            if not req.acknowledge_negative:
                raise NeedsAckError([{
                    "code": "NEGATIVE_STOCK",
                    "message": "This adjustment will make stock negative.",
                    "data": {"current_base": current, "projected_base": current + signed_qty},
                }])

        now = self._clock.now_utc()
        txn_no = self._repo.next_txn_number(firm_id, firm.short_code)
        txn = Transaction(
            id=uuid.uuid4(),
            created_at=now,
            business_id=business_id,
            firm_id=firm_id,
            kind="ADJUSTMENT",
            txn_no=txn_no,
            status="POSTED",
            total_paise=0,
            idempotency_key=key,
            note=req.reason,
            confirmed_at=now,
            created_by_user=actor_user_id,
        )
        self._db.add(txn)
        self._db.flush()
        self._db.add(
            StockMovement(
                id=uuid.uuid4(),
                created_at=now,
                business_id=business_id,
                firm_id=firm_id,
                product_id=req.product_id,
                transaction_id=txn.id,
                qty_base_signed=signed_qty,
                reason=req.reason,
            )
        )
        self._audit.append(
            business_id, actor_user_id, "stock.adjusted", "transaction", str(txn.id),
            {
                "product_id": str(req.product_id), "qty_base_signed": signed_qty,
                "request_hash": request_hash,
            }, now,
        )
        self._db.commit()
        return self.get_transaction(business_id, txn.id)
