from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.errors import DomainError, LLMFailedError, LLMNotConfiguredError
from app.modules.intelligence.ports import AgentRun
from app.modules.queries.sql_agent import SqlAgentService, _scope_sql


@pytest.mark.asyncio
async def test_unanswerable_question_returns_model_explanation_without_sql() -> None:
    runtime = MagicMock()
    runtime.is_configured.return_value = True

    async def respond(task, *_args, **_kwargs):
        return AgentRun(
            output=task.output_type(sql="", explanation="This is outside LedgerFlow's scope."),
            model="local", input_tokens=0, output_tokens=0, latency_ms=1,
            cost_estimate=Decimal(0), retries=0,
        )
    runtime.run = AsyncMock(side_effect=respond)
    db = MagicMock()
    result = await SqlAgentService(
        db, runtime, Settings(_env_file=None, SQL_AGENT_ENABLED=True)
    ).run_freeform(
        uuid4(), uuid4(), "What is the weather?",
    )
    assert result["meta"]["assistant_answer"] == "This is outside LedgerFlow's scope."
    db.execute.assert_not_called()


@pytest.mark.asyncio
async def test_empty_model_answer_and_disabled_agent_are_errors() -> None:
    runtime = MagicMock()
    runtime.is_configured.return_value = True

    async def respond(task, *_args, **_kwargs):
        return AgentRun(
            output=task.output_type(sql="", explanation=""),
            model="local", input_tokens=0, output_tokens=0, latency_ms=1,
            cost_estimate=Decimal(0), retries=0,
        )
    runtime.run = AsyncMock(side_effect=respond)
    service = SqlAgentService(
        MagicMock(), runtime, Settings(_env_file=None, SQL_AGENT_ENABLED=True)
    )
    with pytest.raises(LLMFailedError, match="did not provide"):
        await service.run_freeform(uuid4(), uuid4(), "question")
    disabled = SqlAgentService(
        MagicMock(), runtime, Settings(_env_file=None, SQL_AGENT_ENABLED=False)
    )
    with pytest.raises(LLMNotConfiguredError, match="enabled"):
        await disabled.run_freeform(uuid4(), uuid4(), "question")


@pytest.mark.asyncio
async def test_invalid_sql_is_retried_with_original_question_and_scoped() -> None:
    runtime = MagicMock()
    runtime.is_configured.return_value = True
    async def respond(task, *_args, **_kwargs):
        sql = (
            "DELETE FROM analytics.v_stock" if runtime.run.call_count == 1
            else "SELECT product_name FROM analytics.v_stock"
        )
        return AgentRun(
            output=task.output_type(sql=sql, explanation="Stock"),
            model="local", input_tokens=0, output_tokens=0, latency_ms=1,
            cost_estimate=Decimal(0), retries=0,
        )
    runtime.run = AsyncMock(side_effect=respond)
    service = SqlAgentService(
        MagicMock(), runtime, Settings(_env_file=None, SQL_AGENT_ENABLED=True)
    )
    service._execute = MagicMock(return_value=([{"product_name": "Rice"}], 1))
    firm_id = uuid4()
    result = await service.run_freeform(uuid4(), firm_id, "Which products?")
    assert result["rows"] == [{"product_name": "Rice"}]
    assert runtime.run.call_count == 2
    assert "Which products?" in runtime.run.call_args.args[0].user_prompt
    assert str(firm_id) in service._execute.call_args.args[0]


@pytest.mark.asyncio
async def test_failed_sql_execution_is_retried_once() -> None:
    runtime = MagicMock()
    runtime.is_configured.return_value = True

    async def respond(task, *_args, **_kwargs):
        return AgentRun(
            output=task.output_type(
                sql="SELECT product_name FROM analytics.v_stock", explanation="Stock",
            ),
            model="local", input_tokens=0, output_tokens=0, latency_ms=1,
            cost_estimate=Decimal(0), retries=0,
        )

    runtime.run = AsyncMock(side_effect=respond)
    service = SqlAgentService(
        MagicMock(), runtime, Settings(_env_file=None, SQL_AGENT_ENABLED=True)
    )
    service._execute = MagicMock(side_effect=[
        DomainError("QUERY_FAILED", "Could not execute"),
        ([{"product_name": "Rice"}], 1),
    ])
    result = await service.run_freeform(uuid4(), uuid4(), "Which products?")
    assert result["rows"] == [{"product_name": "Rice"}]
    assert runtime.run.call_count == 2


def test_query_allows_boolean_connectors_in_filters() -> None:
    firm_id = uuid4()
    sql = _scope_sql(
        "SELECT COALESCE(SUM(total_rupees), 0) FROM analytics.v_transactions "
        "WHERE is_effective AND (kind = 'SALE' OR kind = 'PURCHASE')",
        firm_id,
    )
    assert str(firm_id) in sql
    assert "AND" in sql and "OR" in sql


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
