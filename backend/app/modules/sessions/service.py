"""Sessions service: create, apply ops, pause, resume, cancel, and evaluate drafts."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import NotFoundError, VersionConflictError
from app.db.models import (
    ClarificationRow, DraftSession, Party, Product, StockMovement, Transaction, TransactionLine,
    Utterance,
)
from app.domain.clarifications import Clarification, Option, ValueType
from app.domain.draft import (
    Draft, DraftOp, EntitySlot, MatchState, SetParty, TxnKind, UpdateLine, apply_op,
)
from app.domain.issues import Severity
from app.domain.numbers_hi import extract_numbers
from app.domain.session_states import SessionEvent, SessionStatus, next_status
from app.domain.text import normalize
from app.domain.validation import Evaluation, ValidationContext, evaluate
from app.modules.catalogue.service import CatalogueService
from app.modules.sessions.repository import SessionRepository
from app.modules.sessions.schemas import (
    ClarificationView,
    SessionLineView,
    SessionView,
    SlotView,
)


class SessionService:
    """Manages interruptible draft sessions and deterministic evaluation."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        clock: Clock,
        catalogue: CatalogueService,
    ) -> None:
        self._db = db
        self._repo = SessionRepository(db)
        self._settings = settings
        self._clock = clock
        self._catalogue = catalogue

    def list_open_sessions(self, business_id: UUID, firm_id: UUID) -> list[SessionView]:
        """List complete open draft views for the selected firm."""
        rows = self._repo.list_open_sessions(business_id, firm_id)
        return [self._to_view(business_id, row) for row in rows]

    def get_session(self, business_id: UUID, session_id: UUID) -> SessionView:
        """Fetch and evaluate a single draft session."""
        row = self._repo.get_session(business_id, session_id)
        if row is None:
            raise NotFoundError("Draft session not found.")
        return self._to_view(business_id, row)

    def create_session(
        self,
        business_id: UUID,
        firm_id: UUID,
        kind: TxnKind,
        party_id: UUID | None = None,
        auth_session_id: UUID | None = None,
        ops: list[DraftOp] | None = None,
        source: str = "MANUAL",
        utterance_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> SessionView:
        """Create a new draft session, optionally applying initial ops."""
        self._catalogue.get_firm(business_id, firm_id)
        now = self._clock.now_utc()
        draft = Draft(kind=kind, firm_id=firm_id)
        if party_id is not None:
            draft = apply_op(
                draft,
                SetParty(party=EntitySlot(id=party_id, state=MatchState.CHOSEN)),
            )
        all_ops: list[DraftOp] = list(ops or [])
        for op in all_ops:
            draft = apply_op(draft, op)

        draft, defaults = self._apply_recent_prices(
            business_id, firm_id, draft, {}, utterance_id,
        )
        all_ops.extend(defaults)
        ev = self.evaluate_draft(business_id, firm_id, draft)
        status = SessionStatus.READY if ev.ready else SessionStatus.DRAFT
        row = self._repo.create_session(
            business_id=business_id,
            firm_id=firm_id,
            kind=kind.value,
            status=status.value,
            draft_json=draft.model_dump(mode="json"),
            party_id=draft.party.id,
            auth_session_id=auth_session_id,
            now=now,
        )
        if all_ops:
            self._repo.append_event(
                session_id=row.id,
                ops=[op.model_dump(mode="json") for op in all_ops],
                source=source,
                utterance_id=utterance_id,
                run_id=run_id,
                now=now,
            )
        self._db.commit()
        return self._to_view(business_id, row, ev=ev)

    def apply_ops(
        self,
        business_id: UUID,
        session_id: UUID,
        expected_version: int,
        ops: list[DraftOp],
        source: str = "MANUAL",
        utterance_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> SessionView:
        """Apply DraftOps to an existing session with optimistic version check."""
        row = self._repo.get_session(business_id, session_id, for_update=True)
        if row is None:
            raise NotFoundError("Draft session not found.")
        if row.version != expected_version:
            raise VersionConflictError(self._to_view(business_id, row).model_dump(mode="json"))

        draft = Draft.model_validate(row.draft)
        previous_products = {
            line.line_id: (line.product.id, line.product.state) for line in draft.lines
        }
        for op in ops:
            draft = apply_op(draft, op)

        draft, defaults = self._apply_recent_prices(
            business_id, row.firm_id, draft, previous_products, utterance_id,
        )
        all_ops = [*ops, *defaults]
        ev = self.evaluate_draft(business_id, row.firm_id, draft)
        new_status = next_status(SessionStatus(row.status), SessionEvent.OP_APPLIED, ready=ev.ready)
        now = self._clock.now_utc()

        row.draft = draft.model_dump(mode="json")
        row.party_id = draft.party.id
        row.status = new_status.value
        row.version += 1
        row.updated_at = now
        self._repo.cancel_open_clarifications(business_id, row.id, None, now)
        self._repo.append_event(
            session_id=row.id,
            ops=[op.model_dump(mode="json") for op in all_ops],
            source=source,
            utterance_id=utterance_id,
            run_id=run_id,
            now=now,
        )
        self._db.commit()
        return self._to_view(business_id, row, ev=ev)

    def _apply_recent_prices(
        self, business_id: UUID, firm_id: UUID, draft: Draft,
        previous_products: dict[str, tuple[UUID | None, MatchState | None]],
        utterance_id: UUID | None,
    ) -> tuple[Draft, list[UpdateLine]]:
        if draft.kind not in (TxnKind.SALE, TxnKind.PURCHASE):
            return draft, []
        if utterance_id is not None:
            utterance = self._db.get(Utterance, utterance_id)
            if utterance is not None:
                text = normalize(utterance.text)
                quantities = sum(
                    line.quantity is not None and line.line_id not in previous_products
                    for line in draft.lines
                )
                if len(extract_numbers(text)) > quantities or any(
                    word in text.split() for word in ("rate", "price", "rupaye", "rupees", "daam")
                ):
                    uncertain: list[UpdateLine] = []
                    for line in draft.lines:
                        if (
                            line.line_id not in previous_products and line.rate_paise is None
                            and "rate" not in line.ungrounded
                        ):
                            op = UpdateLine(
                                line_id=line.line_id, ungrounded=[*line.ungrounded, "rate"],
                            )
                            draft = apply_op(draft, op)
                            uncertain.append(op)
                    return draft, uncertain
        defaults: list[UpdateLine] = []
        for line in draft.lines:
            product_id = line.product.id
            if (
                product_id is None or line.product.state not in (MatchState.CHOSEN, MatchState.VERIFIED)
                or line.rate_paise is not None or "rate" in line.ungrounded
                or previous_products.get(line.line_id) in (
                    (product_id, MatchState.CHOSEN), (product_id, MatchState.VERIFIED),
                )
            ):
                continue
            price = self._db.execute(
                select(TransactionLine.rate_paise, TransactionLine.rate_unit)
                .join(Transaction, Transaction.id == TransactionLine.transaction_id)
                .where(
                    Transaction.business_id == business_id, Transaction.firm_id == firm_id,
                    Transaction.kind == draft.kind.value, Transaction.status == "POSTED",
                    TransactionLine.product_id == product_id,
                )
                .order_by(Transaction.confirmed_at.desc(), Transaction.id.desc(), TransactionLine.line_no.desc())
                .limit(1)
            ).first()
            if price is not None:
                op = UpdateLine(
                    line_id=line.line_id, rate_paise=price.rate_paise, rate_unit=price.rate_unit,
                    rate_source="last_sale" if draft.kind == TxnKind.SALE else "last_purchase",
                )
                draft = apply_op(draft, op)
                defaults.append(op)
            else:
                product = self._db.scalar(select(Product).where(
                    Product.id == product_id, Product.business_id == business_id,
                    Product.reference_price_source == "DEMO",
                ))
                if product is not None:
                    rate = (
                        product.reference_sale_paise if draft.kind == TxnKind.SALE
                        else product.reference_purchase_paise
                    )
                    if rate is not None and product.reference_price_unit:
                        op = UpdateLine(
                            line_id=line.line_id, rate_paise=rate,
                            rate_unit=product.reference_price_unit, rate_source="demo_reference",
                        )
                        draft = apply_op(draft, op)
                        defaults.append(op)
        return draft, defaults

    def transition(
        self,
        business_id: UUID,
        session_id: UUID,
        expected_version: int,
        event: SessionEvent,
    ) -> SessionView:
        """Pause, resume, or cancel a draft session."""
        row = self._repo.get_session(business_id, session_id, for_update=True)
        if row is None:
            raise NotFoundError("Draft session not found.")
        if row.version != expected_version:
            raise VersionConflictError(self._to_view(business_id, row).model_dump(mode="json"))

        draft = Draft.model_validate(row.draft)
        ev = self.evaluate_draft(business_id, row.firm_id, draft)
        new_status = next_status(SessionStatus(row.status), event, ready=ev.ready)
        now = self._clock.now_utc()
        row.status = new_status.value
        row.version += 1
        row.updated_at = now
        if event == SessionEvent.CANCEL:
            self._repo.cancel_open_clarifications(business_id, row.id, None, now)
        self._db.commit()
        return self._to_view(business_id, row, ev=ev)

    def evaluate_draft(
        self,
        business_id: UUID,
        firm_id: UUID,
        draft: Draft,
        acknowledged: frozenset[str] = frozenset(),
    ) -> Evaluation:
        """Evaluate a Draft against live catalogue and stock."""
        products = self._catalogue.load_product_infos(business_id)
        stock_base = self._load_firm_stock(business_id, firm_id)
        ctx = ValidationContext(
            products=products,
            party_exists=lambda pid: self._catalogue.party_exists(business_id, pid),
            stock_base=stock_base,
            acknowledged=acknowledged,
            allow_negative_with_ack=self._settings.ALLOW_NEGATIVE_STOCK_WITH_ACK,
        )
        return evaluate(draft, ctx)

    def _load_firm_stock(self, business_id: UUID, firm_id: UUID) -> dict[UUID, int]:
        rows = self._db.execute(
            select(StockMovement.product_id, func.coalesce(func.sum(StockMovement.qty_base_signed), 0))
            .where(StockMovement.business_id == business_id, StockMovement.firm_id == firm_id)
            .group_by(StockMovement.product_id)
        ).all()
        return {r[0]: int(r[1]) for r in rows}

    def _resolve_party_label(self, business_id: UUID, slot: EntitySlot) -> str | None:
        if slot.id is not None:
            party = self._db.scalar(
                select(Party).where(Party.id == slot.id, Party.business_id == business_id)
            )
            if party is not None:
                return f"{party.name} ({party.locality})" if party.locality else party.name
        return slot.mention

    def _to_view(
        self,
        business_id: UUID,
        row: DraftSession,
        ev: Evaluation | None = None,
    ) -> SessionView:
        draft = Draft.model_validate(row.draft)
        evaluation = ev or self.evaluate_draft(business_id, row.firm_id, draft)
        products = self._catalogue.load_product_infos(business_id)

        comp_map = {cl.line_id: cl for cl in evaluation.computed.lines}
        line_views: list[SessionLineView] = []
        for line in draft.lines:
            cl = comp_map.get(line.line_id)
            p_label = (
                products[line.product.id].name
                if line.product.id and line.product.id in products
                else line.product.mention
            )
            line_issues = [
                iss.model_dump(mode="json")
                for iss in evaluation.issues
                if iss.path.startswith(f"lines.{line.line_id}.")
            ]
            line_views.append(
                SessionLineView(
                    line_id=line.line_id,
                    product=SlotView(
                        id=line.product.id,
                        label=p_label,
                        state=line.product.state.value if line.product.state else None,
                    ),
                    quantity=line.quantity,
                    unit=line.unit,
                    qty_display=cl.qty_display if cl else None,
                    rate_paise=line.rate_paise,
                    rate_unit=line.rate_unit,
                    rate_source=line.rate_source,
                    amount_paise=cl.amount_paise if cl else None,
                    issues=line_issues,
                )
            )

        clar_row = self._repo.get_open_clarification_for_session(business_id, row.id)
        clar_view = self._clar_view(clar_row) if clar_row else None

        blocking = [i.model_dump(mode="json") for i in evaluation.issues if i.severity == Severity.BLOCKING]
        warnings = [i.model_dump(mode="json") for i in evaluation.issues if i.severity == Severity.WARNING]

        return SessionView(
            id=row.id,
            firm_id=row.firm_id,
            kind=row.kind,
            status=row.status,
            version=row.version,
            party=SlotView(
                id=draft.party.id,
                label=self._resolve_party_label(business_id, draft.party),
                state=draft.party.state.value if draft.party.state else None,
            ),
            lines=line_views,
            payments=evaluation.computed.payments,
            amount_paise=draft.amount_paise,
            note=draft.note,
            total_paise=evaluation.computed.total_paise,
            issues=blocking,
            warnings=warnings,
            ready=evaluation.ready,
            open_clarification=clar_view,
            committed_txn_id=row.committed_txn_id,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _clar_view(row: ClarificationRow) -> ClarificationView:
        clar = Clarification.model_validate(row.payload)
        return ClarificationView(
            id=row.id,
            kind=clar.kind.value,
            question=clar.question,
            options=[Option.model_validate(o) for o in clar.options],
            expects=ValueType(clar.expects) if clar.expects else None,
            session_id=row.session_id,
        )
