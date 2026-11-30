from datetime import date
from unittest.mock import MagicMock
from uuid import UUID

from app.core.config import Settings
from app.modules.queries.template_service import TemplateQueryService, _period_bounds


def test_last_month_period_crosses_year_boundary() -> None:
    assert _period_bounds("LAST_MONTH", date(2026, 1, 15)) == (
        date(2025, 12, 1), date(2025, 12, 31)
    )


def test_template_binds_named_party_and_product_filters() -> None:
    service = TemplateQueryService(MagicMock(), Settings(_env_file=None))
    party, product = UUID(int=1), UUID(int=2)
    binds = service._build_binds("STOCK_LEVEL", UUID(int=3), UUID(int=4), {
        "party_id": str(party), "product_id": str(product),
    })
    assert binds["party_id"] == party
    assert binds["product_id"] == product
