from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.errors import DomainError, NotFoundError
from app.db.base import Base
from app.db.models import (
    Business,
    Firm,
    LedgerEntry,
    Party,
    PaymentPartRow,
    Product,
    StockMovement,
    Transaction,
    TransactionLine,
)
from app.modules.auth.api import get_current_principal
from app.modules.ledger.api import get_read_service, router
from app.modules.ledger.read_service import LedgerReadService
from app.modules.ledger.schemas import DashboardView


def test_dashboard_scopes_firm_and_counts_reversals_on_their_local_day() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    business, firm, other_firm, customer, supplier, archived, product = (uuid4() for _ in range(7))
    clock = Clock("Asia/Kolkata")
    catalogue = MagicMock()
    catalogue.get_firm.return_value.name = "Test firm"
    catalogue.load_product_infos.return_value = {}

    def transaction(kind: str, amount: int, when: datetime, firm_id=firm, **kwargs):
        return Transaction(
            id=uuid4(),
            business_id=business,
            firm_id=firm_id,
            kind=kind,
            txn_no=str(uuid4()),
            status=kwargs.pop("status", "POSTED"),
            total_paise=amount,
            idempotency_key=str(uuid4()),
            confirmed_at=when,
            **kwargs,
        )

    with Session(engine) as db:
        db.add(Business(id=business, name="Test business"))
        db.flush()
        db.add_all(
            [
                Firm(
                    id=firm, business_id=business, name="Test firm", short_code="TEST", aliases=[]
                ),
                Firm(
                    id=other_firm,
                    business_id=business,
                    name="Other firm",
                    short_code="OTHER",
                    aliases=[],
                ),
                Party(
                    id=customer,
                    business_id=business,
                    name="Customer",
                    kind="CUSTOMER",
                    aliases=[],
                    is_active=True,
                ),
                Party(
                    id=supplier,
                    business_id=business,
                    name="Supplier",
                    kind="SUPPLIER",
                    aliases=[],
                    is_active=True,
                ),
                Party(
                    id=archived,
                    business_id=business,
                    name="Archived",
                    kind="CUSTOMER",
                    aliases=[],
                    is_active=False,
                ),
                Product(
                    id=product,
                    business_id=business,
                    name="Rice",
                    dimension="MASS",
                    display_unit="kg",
                    is_loose=True,
                    reorder_level_base=1000,
                    is_active=True,
                    aliases=[],
                ),
            ]
        )
        db.flush()
        sale = transaction(
            "SALE", 12000, datetime(2026, 1, 2, 18, 30, tzinfo=UTC), status="REVERSED"
        )
        purchase = transaction("PURCHASE", 5000, datetime(2026, 1, 3, 10, tzinfo=UTC))
        receipt = transaction("RECEIPT", 5000, datetime(2026, 1, 3, 11, tzinfo=UTC))
        reversal = transaction(
            "REVERSAL",
            12000,
            datetime(2026, 1, 3, 18, 30, tzinfo=UTC),
            reverses_txn_id=sale.id,
        )
        other = transaction(
            "SALE", 999999, datetime(2026, 1, 3, 12, tzinfo=UTC), firm_id=other_firm
        )
        db.add_all([sale, purchase, receipt, other])
        db.flush()
        db.add(reversal)
        db.flush()
        db.add_all(
            [
                StockMovement(
                    business_id=business,
                    firm_id=firm,
                    product_id=product,
                    transaction_id=sale.id,
                    qty_base_signed=-2000,
                    reason="SALE",
                ),
                StockMovement(
                    business_id=business,
                    firm_id=firm,
                    product_id=product,
                    transaction_id=purchase.id,
                    qty_base_signed=2000,
                    reason="PURCHASE",
                ),
                StockMovement(
                    business_id=business,
                    firm_id=firm,
                    product_id=product,
                    transaction_id=reversal.id,
                    qty_base_signed=2000,
                    reason="REVERSAL",
                ),
                StockMovement(
                    business_id=business,
                    firm_id=other_firm,
                    product_id=product,
                    transaction_id=other.id,
                    qty_base_signed=9000,
                    reason="SALE",
                ),
                TransactionLine(
                    transaction_id=sale.id,
                    line_no=1,
                    product_id=product,
                    entered_qty=2,
                    entered_unit="kg",
                    qty_base=2000,
                    rate_paise=6000,
                    rate_unit="kg",
                    amount_paise=12000,
                ),
                TransactionLine(
                    transaction_id=purchase.id,
                    line_no=1,
                    product_id=product,
                    entered_qty=2,
                    entered_unit="kg",
                    qty_base=2000,
                    rate_paise=2500,
                    rate_unit="kg",
                    amount_paise=5000,
                ),
                TransactionLine(
                    transaction_id=other.id,
                    line_no=1,
                    product_id=product,
                    entered_qty=1,
                    entered_unit="kg",
                    qty_base=1000,
                    rate_paise=9999,
                    rate_unit="kg",
                    amount_paise=9999,
                ),
            ]
        )
        db.add_all(
            [
                PaymentPartRow(transaction_id=sale.id, mode="CASH", amount_paise=2000),
                PaymentPartRow(transaction_id=sale.id, mode="UDHAAR", amount_paise=10000),
                PaymentPartRow(transaction_id=purchase.id, mode="DIGITAL", amount_paise=3000),
                PaymentPartRow(transaction_id=purchase.id, mode="UDHAAR", amount_paise=2000),
                LedgerEntry(
                    business_id=business,
                    firm_id=firm,
                    party_id=customer,
                    transaction_id=receipt.id,
                    entry_type="RECEIPT",
                    amount_signed=7000,
                ),
                LedgerEntry(
                    business_id=business,
                    firm_id=firm,
                    party_id=supplier,
                    transaction_id=purchase.id,
                    entry_type="BILL",
                    amount_signed=-2000,
                ),
                LedgerEntry(
                    business_id=business,
                    firm_id=firm,
                    party_id=archived,
                    transaction_id=sale.id,
                    entry_type="BILL",
                    amount_signed=1000,
                ),
                LedgerEntry(
                    business_id=business,
                    firm_id=other_firm,
                    party_id=customer,
                    transaction_id=other.id,
                    entry_type="BILL",
                    amount_signed=999999,
                ),
            ]
        )
        db.commit()
        service = LedgerReadService(db, catalogue, clock)
        first = service.get_dashboard(business, firm, date(2026, 1, 3))
        assert (
            first.sales_paise,
            first.purchases_paise,
            first.received_paise,
            first.paid_paise,
        ) == (
            12000,
            5000,
            7000,
            3000,
        )
        assert (first.receivable_paise, first.payable_paise) == (8000, 2000)
        assert (first.product_count, first.low_stock_count) == (1, 0)
        assert all(row.firm_id == firm for row in first.recent_transactions)
        detail = service.get_product_detail(business, firm, product)
        assert detail.qty_base == 2000
        assert len(detail.movements) == 3
        assert {price.rate_paise for price in detail.prices} == {2500, 6000}
        assert next(price.status for price in detail.prices if price.kind == "SALE") == "REVERSED"
        with pytest.raises(NotFoundError):
            service.get_product_detail(uuid4(), firm, product)
        second = service.get_dashboard(business, firm, date(2026, 1, 4))
        assert (second.sales_paise, second.received_paise) == (-12000, -2000)
        with pytest.raises(DomainError, match="dashboard date"):
            service.get_dashboard(business, firm, date.max)


def test_dashboard_route_uses_authenticated_business_and_requested_date() -> None:
    business, firm = uuid4(), uuid4()
    service = MagicMock()
    service.get_dashboard.return_value = DashboardView(
        firm_id=firm,
        firm_name="Test firm",
        date=date(2026, 1, 3),
        sales_paise=12000,
        purchases_paise=0,
        received_paise=0,
        paid_paise=0,
        receivable_paise=12000,
        payable_paise=0,
        product_count=0,
        low_stock_count=0,
        recent_transactions=[],
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_principal] = lambda: SimpleNamespace(business_id=business)
    app.dependency_overrides[get_read_service] = lambda: service
    with TestClient(app) as client:
        response = client.get(f"/api/v1/firms/{firm}/dashboard", params={"day": "2026-01-03"})
        assert response.status_code == 200
        assert response.json()["sales_paise"] == 12000
        service.get_dashboard.assert_called_once_with(business, firm, date(2026, 1, 3))
        assert client.get(f"/api/v1/firms/{firm}/dashboard?day=invalid").status_code == 422
