import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.crypto import FieldCipher
from app.core.errors import DomainError, NeedsAckError
from app.db.base import Base
from app.db.models import AuditLog, Business, Firm, Product, StockMovement
from app.modules.catalogue.match_index import MatchIndexCache
from app.modules.catalogue.service import CatalogueService
from app.modules.ledger.read_service import LedgerReadService
from app.modules.ledger.reversal_service import ReversalService
from app.modules.ledger.schemas import StockAdjustmentRequest


def test_adjustment_retry_validation_and_negative_acknowledgement() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, product, request_id = (uuid4() for _ in range(4))
    with Session(engine) as db:
        db.add(Business(id=business, name="Synthetic"))
        db.flush()
        db.add_all([
            Firm(id=firm, business_id=business, name="Firm", short_code="F", aliases=[]),
            Product(id=product, business_id=business, name="Rice", dimension="MASS",
                    display_unit="kg", is_loose=True, reorder_level_base=0, aliases=[]),
        ])
        db.commit()
        catalogue = CatalogueService(db, FieldCipher(Fernet.generate_key()), MatchIndexCache())
        service = LedgerReadService(db, catalogue, Clock())
        lock = patch("app.modules.ledger.read_service.acquire_firm_stock_lock") if (
            engine.dialect.name == "sqlite"
        ) else None
        if lock:
            lock.start()
        try:
            req = StockAdjustmentRequest(
                product_id=product, quantity="2", unit="kg", direction="IN",
                reason="Count correction", client_request_id=request_id,
            )
            first = service.record_stock_adjustment(business, firm, None, req)
            retry = service.record_stock_adjustment(business, firm, None, req)
            assert first.id == retry.id
            assert db.scalar(
                select(func.count()).select_from(StockMovement).where(
                    StockMovement.business_id == business
                )
            ) == 1
            assert db.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.business_id == business)
            ) == 1
            with pytest.raises(DomainError, match="different stock adjustment"):
                service.record_stock_adjustment(
                    business, firm, None, req.model_copy(update={"quantity": "3"}),
                )
            with pytest.raises(ValidationError):
                StockAdjustmentRequest(
                    product_id=product, quantity="-2", unit="kg", direction="IN", reason="wrong",
                )
            for quantity in ("0", ".0001"):
                with pytest.raises(DomainError):
                    service.record_stock_adjustment(
                        business, firm, None,
                        req.model_copy(update={"quantity": quantity, "client_request_id": uuid4()}),
                    )
            with pytest.raises(DomainError, match="supported stock limit"):
                service.record_stock_adjustment(
                    business, firm, None,
                    req.model_copy(update={
                        "quantity": "999999999999999", "unit": "tonne",
                        "client_request_id": uuid4(),
                    }),
                )
            with pytest.raises(DomainError, match="Unknown unit"):
                service.record_stock_adjustment(
                    business, firm, None,
                    req.model_copy(update={"unit": "unknown", "client_request_id": uuid4()}),
                )
            out = StockAdjustmentRequest(
                product_id=product, quantity="3", unit="kg", direction="OUT",
                reason="Spoilage", client_request_id=uuid4(),
            )
            with pytest.raises(NeedsAckError):
                service.record_stock_adjustment(business, firm, None, out)
            strict = LedgerReadService(db, catalogue, Clock(), allow_negative_with_ack=False)
            with pytest.raises(DomainError, match="make stock negative"):
                strict.record_stock_adjustment(
                    business, firm, None, out.model_copy(update={"acknowledge_negative": True}),
                )
            assert db.scalar(
                select(func.sum(StockMovement.qty_base_signed)).where(
                    StockMovement.business_id == business
                )
            ) == 2000
            accepted = service.record_stock_adjustment(
                business, firm, None, out.model_copy(update={"acknowledge_negative": True}),
            )
            assert service.record_stock_adjustment(business, firm, None, out).id == accepted.id
            assert db.scalar(
                select(func.sum(StockMovement.qty_base_signed)).where(
                    StockMovement.business_id == business
                )
            ) == -1000
        finally:
            if lock:
                lock.stop()


@pytest.mark.skipif(
    not os.environ.get("LEDGERFLOW_TEST_POSTGRES"),
    reason="Requires an explicitly supplied disposable PostgreSQL database",
)
def test_postgres_concurrent_adjustments_and_reversal() -> None:
    engine = create_engine(os.environ["LEDGERFLOW_TEST_POSTGRES"])
    Base.metadata.create_all(engine)
    business, firm, product = (uuid4() for _ in range(3))
    cipher = FieldCipher(Fernet.generate_key())

    def services(db: Session) -> tuple[LedgerReadService, ReversalService]:
        catalogue = CatalogueService(db, cipher, MatchIndexCache())
        return LedgerReadService(db, catalogue, Clock()), ReversalService(db, Clock(), catalogue)

    def adjustment(direction: str, reason: str) -> StockAdjustmentRequest:
        return StockAdjustmentRequest(
            product_id=product, quantity="2", unit="kg", direction=direction,
            reason=reason, client_request_id=uuid4(),
        )

    with Session(engine) as db:
        db.add(Business(id=business, name="Synthetic concurrency test"))
        db.flush()
        db.add_all([
            Firm(id=firm, business_id=business, name="Firm", short_code="CON", aliases=[]),
            Product(id=product, business_id=business, name="Rice", dimension="MASS",
                    display_unit="kg", is_loose=True, reorder_level_base=0, aliases=[]),
        ])
        db.commit()
        initial = services(db)[0].record_stock_adjustment(
            business, firm, None, adjustment("IN", "Initial count"),
        )

    barrier = Barrier(2)

    def remove_stock() -> str:
        with Session(engine) as db:
            barrier.wait(timeout=10)
            try:
                services(db)[0].record_stock_adjustment(
                    business, firm, None, adjustment("OUT", "Concurrent removal"),
                )
                return "posted"
            except NeedsAckError:
                db.rollback()
                return "needs acknowledgement"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(remove_stock) for _ in range(2)]
        assert sorted(f.result(timeout=15) for f in results) == ["needs acknowledgement", "posted"]

    barrier = Barrier(2)

    def reverse() -> str:
        with Session(engine) as db:
            barrier.wait(timeout=10)
            result = services(db)[1].reverse_transaction(business, None, initial.id, "Correction")
            return str(result.id)

    def add_stock() -> str:
        with Session(engine) as db:
            barrier.wait(timeout=10)
            return str(services(db)[0].record_stock_adjustment(
                business, firm, None, adjustment("IN", "Concurrent count"),
            ).id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reversal = pool.submit(reverse)
        addition = pool.submit(add_stock)
        assert reversal.result(timeout=15) != addition.result(timeout=15)
    with Session(engine) as db:
        assert db.scalar(
            select(func.sum(StockMovement.qty_base_signed)).where(
                StockMovement.business_id == business, StockMovement.product_id == product,
            )
        ) == 0
    engine.dispose()
