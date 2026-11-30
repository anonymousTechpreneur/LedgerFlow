"""SQL agent: LLM-driven freeform query over analytics views.

Guards:
  - SELECT-only (no DML)
  - Only analytics.* schema views allowed
  - app.business_id SET before every execute
  - Row cap and 3-second timeout
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from uuid import UUID

import sqlglot
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlglot import exp
from sqlglot.errors import ParseError

from app.core.config import Settings
from app.core.errors import DomainError, LLMFailedError, LLMNotConfiguredError
from app.core.logging import get_logger
from app.modules.intelligence.ports import AgentRuntime, AgentTask
from app.modules.queries.schemas import QueryResult

log = get_logger(__name__)

_SQL_PROMPT_PATH = Path(__file__).parent.parent / "intelligence" / "prompts" / "sql_system.md"

_FIRM_VIEWS = {
    "v_transactions", "v_transaction_lines", "v_payments", "v_party_balances", "v_stock"
}
_BUSINESS_VIEWS = {"v_firms", "v_parties", "v_products"}
_ALLOWED_FUNCTIONS = {
    "ABS", "AVG", "CAST", "COALESCE", "COUNT", "CURRENT_DATE", "DATE_TRUNC",
    "EXTRACT", "MAX", "MIN", "NULLIF", "ROUND", "SUM", "TIMESTAMP_TRUNC",
}


def _scope_sql(sql: str, firm_id: UUID) -> str:
    """Validate generated SELECT and constrain every firm-specific view."""
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except ParseError as exc:
        raise DomainError("INVALID_SQL", "The generated query is not valid SQL.") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise DomainError("INVALID_SQL", "Only one SELECT query is allowed.")
    query = statements[0]
    if query.find(exp.With) or query.find(exp.Into) or query.find(exp.Lock):
        raise DomainError("INVALID_SQL", "This query contains an unsupported SQL operation.")
    for function in query.find_all(exp.Func):
        if not isinstance(function, exp.Connector) and (
            isinstance(function, exp.Anonymous) or function.sql_name() not in _ALLOWED_FUNCTIONS
        ):
            raise DomainError("INVALID_SQL", "The query contains an unsupported function.")
    tables = list(query.find_all(exp.Table))
    if not tables:
        raise DomainError("INVALID_SQL", "The query must use an analytics view.")
    for table in tables:
        name = table.name.lower()
        if (
            table.catalog
            or table.db.lower() != "analytics"
            or name not in _FIRM_VIEWS | _BUSINESS_VIEWS
        ):
            raise DomainError("INVALID_SQL", "Only approved analytics views may be queried.")
        if name in _FIRM_VIEWS or name == "v_firms":
            scoped = (
                exp.select("*")
                .from_(exp.table_(name, db="analytics"))
                .where(exp.column("firm_id").eq(exp.Literal.string(str(firm_id))))
            )
            table.replace(scoped.subquery(alias=table.alias_or_name))
    return query.sql(dialect="postgres")


class SqlAgentService:
    """Execute a freeform natural-language query via LLM → validated SQL.

    Not instantiated when SQL_AGENT_ENABLED=false or LLM not configured.
    """

    def __init__(self, db: Session, runtime: AgentRuntime, settings: Settings) -> None:
        self._db = db
        self._runtime = runtime
        self._settings = settings

    async def run_freeform(
        self, business_id: UUID, firm_id: UUID, question: str, run_id: UUID | None = None
    ) -> dict[str, Any]:
        """Translate *question* to analytics SQL, execute, and return rows."""
        if not self._settings.SQL_AGENT_ENABLED:
            raise LLMNotConfiguredError("Freeform questions require the SQL agent to be enabled.")
        if not self._runtime.is_configured("sql"):
            raise LLMNotConfiguredError("SQL agent")

        sys_prompt = _SQL_PROMPT_PATH.read_text(encoding="utf-8")
        class SqlOutput(BaseModel):
            sql: str
            explanation: str = ""

        prompt = question
        for attempt in range(2):
            task: AgentTask[SqlOutput] = AgentTask(
                agent="sql",
                system_prompt=sys_prompt,
                user_prompt=prompt,
                output_type=SqlOutput,
                timeout_s=self._settings.LLM_TIMEOUT_S,
                schema_retries=self._settings.LLM_SCHEMA_RETRIES,
            )
            agent_run = await self._runtime.run(task, business_id, run_id=run_id)
            sql = agent_run.output.sql.strip()
            if not sql:
                explanation = agent_run.output.explanation.strip()
                if not explanation:
                    raise LLMFailedError(
                        "The AI did not provide a query or an answer. Please rephrase."
                    )
                return QueryResult(
                    template=None, rows=[], total=0, meta={"assistant_answer": explanation},
                ).model_dump()
            try:
                scoped_sql = _scope_sql(sql, firm_id)
                rows, elapsed_ms = self._execute(scoped_sql, business_id)
                break
            except DomainError as exc:
                if attempt or exc.code not in ("INVALID_SQL", "QUERY_FAILED"):
                    raise
                log.warning("sql_agent.retry", reason=exc.code)
                prompt = (
                    f"Original question:\n{question}\n\n"
                    f"The previous SQL could not be validated or executed:\n{sql}\n"
                    "Correct the SQL. Use only listed views and columns, and make all table "
                    "aliases consistent. Return empty SQL if the question cannot be answered."
                )

        truncated = len(rows) > self._settings.SQL_AGENT_MAX_ROWS
        rows = rows[:self._settings.SQL_AGENT_MAX_ROWS]
        return QueryResult(
            template=None,
            rows=rows,
            total=len(rows),
            truncated=truncated,
            meta={
                "explanation": agent_run.output.explanation,
                "elapsed_ms": elapsed_ms,
                "generated_query": True,
            },
        ).model_dump()

    def _execute(self, scoped_sql: str, business_id: UUID) -> tuple[list[dict[str, Any]], int]:
        try:
            with self._db.begin_nested():
                self._db.execute(text("SET LOCAL ROLE lf_analytics"))
                self._db.execute(
                    text("SELECT set_config('app.business_id', :bid, true)"),
                    {"bid": str(business_id)},
                )
                self._db.execute(
                    text("SELECT set_config('statement_timeout', :timeout, true)"),
                    {"timeout": str(self._settings.SQL_AGENT_TIMEOUT_MS)},
                )
                t0 = time.perf_counter()
                result = self._db.execute(
                    text(f"SELECT * FROM ({scoped_sql}) AS ledgerflow_result LIMIT :row_limit"),  # noqa: S608
                    {"row_limit": self._settings.SQL_AGENT_MAX_ROWS + 1},
                )
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                rows = [dict(r._mapping) for r in result]
                self._db.execute(text("RESET ROLE"))
        except SQLAlchemyError as exc:
            log.warning("sql_agent.exec_error", error_type=type(exc).__name__)
            raise DomainError(
                "QUERY_FAILED", "The generated analytics query could not be executed."
            ) from exc
        return rows, elapsed_ms
