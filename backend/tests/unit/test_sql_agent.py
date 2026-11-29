from uuid import uuid4

import pytest

from app.core.errors import DomainError
from app.modules.queries.sql_agent import _scope_sql


def test_query_scopes_each_firm_specific_view() -> None:
    firm_id = uuid4()
    sql = _scope_sql(
        "SELECT b.party_name FROM analytics.v_party_balances b "
        "JOIN analytics.v_transactions t ON t.party_id = b.party_id",
        firm_id,
    )
    assert sql.count(str(firm_id)) == 2
    assert "analytics.v_party_balances" in sql
    assert "analytics.v_transactions" in sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM analytics.v_transactions "
        "WHERE confirmed_date >= CURRENT_DATE - INTERVAL '30 days'",
        "SELECT DATE_TRUNC('month', confirmed_date), SUM(total_rupees) "
        "FROM analytics.v_transactions GROUP BY 1",
    ],
)
def test_query_accepts_common_date_expressions(sql: str) -> None:
    firm_id = uuid4()
    assert str(firm_id) in _scope_sql(sql, firm_id)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM party",
        "SELECT * FROM analytics.v_stock; DELETE FROM party",
        "SELECT set_config('app.business_id', 'other', true) FROM analytics.v_stock",
        "WITH x AS (SELECT * FROM analytics.v_stock) SELECT * FROM x",
        "SELECT * FROM analytics.unknown",
    ],
)
def test_query_rejects_unscoped_or_unsafe_sql(sql: str) -> None:
    with pytest.raises(DomainError):
        _scope_sql(sql, uuid4())
