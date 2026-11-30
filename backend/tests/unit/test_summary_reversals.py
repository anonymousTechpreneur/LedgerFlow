import os
from datetime import UTC, date, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.core.config import Settings
from app.db.base import Base
from app.db.models import Business, Firm, Transaction
from app.modules.ledger.read_service import LedgerReadService
from app.modules.queries.template_service import TemplateQueryService


@pytest.mark.skipif(
    not os.environ.get("LEDGERFLOW_TEST_POSTGRES"),
    reason="Requires an explicitly supplied disposable PostgreSQL database",
)
def test_summaries_apply_reversals_on_their_local_posting_day() -> None:
    engine = create_engine(os.environ["LEDGERFLOW_TEST_POSTGRES"])
    Base.metadata.create_all(engine)
    business, firm, other_firm = (uuid4() for _ in range(3))

    def txn(kind: str, amount: int, when: datetime, **kwargs: object) -> Transaction:
        return Transaction(
            id=uuid4(), business_id=business, firm_id=firm,
            kind=kind, txn_no=str(uuid4()), total_paise=amount,
            idempotency_key=str(uuid4()), confirmed_at=when,
            status="REVERSED" if kind in {"SALE", "SALE_RETURN", "PURCHASE"} else "POSTED",
            **kwargs,
        )

    with Session(engine) as db:
        db.add(Business(id=business, name="Synthetic report test"))
        db.flush()
        db.add_all([
            Firm(id=firm, business_id=business, name="Firm", short_code="ONE", aliases=[]),
            Firm(id=other_firm, business_id=business, name="Other", short_code="TWO", aliases=[]),
        ])
        sale = txn("SALE", 10000, datetime(2026, 1, 2, 12, tzinfo=UTC))
        sale_return = txn("SALE_RETURN", 2000, datetime(2026, 1, 3, 10, tzinfo=UTC))
        purchase = txn("PURCHASE", 7000, datetime(2026, 1, 3, 10, tzinfo=UTC))
        db.add_all([sale, sale_return, purchase])
        db.flush()
        db.add_all([
            txn("REVERSAL", 10000, datetime(2026, 1, 2, 18, 30, tzinfo=UTC),
                reverses_txn_id=sale.id),
            txn("REVERSAL", 2000, datetime(2026, 1, 4, 10, tzinfo=UTC),
                reverses_txn_id=sale_return.id),
            txn("REVERSAL", 7000, datetime(2026, 1, 4, 10, tzinfo=UTC),
                reverses_txn_id=purchase.id),
            Transaction(
                id=uuid4(), business_id=business, firm_id=other_firm, kind="SALE",
                txn_no=str(uuid4()), total_paise=90000, idempotency_key=str(uuid4()),
                confirmed_at=datetime(2026, 1, 3, 10, tzinfo=UTC), status="POSTED",
            ),
        ])
        db.commit()
        svc = TemplateQueryService(db, Settings(_env_file=None, APP_TIMEZONE="Asia/Kolkata"))
        params = {"from_date": "2026-01-02", "to_date": "2026-01-04"}
        sales_report = svc.run_template(business, firm, "SALES_SUMMARY", params)
        sales = sales_report["rows"]
        assert sales_report["meta"]["net_total_paise"] == "0"
        assert sales_report["meta"]["from_date"] == "2026-01-02"
        purchases = svc.run_template(business, firm, "PURCHASE_SUMMARY", params)["rows"]
        assert sales == [
            {"date": "2026-01-04", "total_amount_paise": 2000,
             "txn_count": 0, "reversal_count": 1},
            {"date": "2026-01-03", "total_amount_paise": -12000,
             "txn_count": 1, "reversal_count": 1},
            {"date": "2026-01-02", "total_amount_paise": 10000,
             "txn_count": 1, "reversal_count": 0},
        ]
        assert purchases == [
            {"date": "2026-01-04", "total_amount_paise": -7000,
             "txn_count": 0, "reversal_count": 1},
            {"date": "2026-01-03", "total_amount_paise": 7000,
             "txn_count": 1, "reversal_count": 0},
        ]
        catalogue = MagicMock()
        catalogue.get_firm.return_value.name = "Firm"
        catalogue.load_product_infos.return_value = {}
        dashboard = LedgerReadService(db, catalogue, Clock("Asia/Kolkata"))
        for day in (date(2026, 1, 2), date(2026, 1, 3), date(2026, 1, 4)):
            overview = dashboard.get_dashboard(business, firm, day)
            sales_total = next((row["total_amount_paise"] for row in sales
                                if row["date"] == day.isoformat()), 0)
            purchase_total = next((row["total_amount_paise"] for row in purchases
                                   if row["date"] == day.isoformat()), 0)
            assert overview.sales_paise == sales_total
            assert overview.purchases_paise == purchase_total
    engine.dispose()
