"""SQL agent: LLM-driven freeform query over analytics views.

Guards:
  - SELECT-only (no DML)
  - Only analytics.* schema views allowed
  - app.business_id SET before every execute
  - Row cap and 3-second timeout
"""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import LLMNotConfiguredError
from app.core.logging import get_logger
from app.modules.intelligence.ports import AgentRuntime, AgentTask
from app.modules.queries.schemas import QueryResult

log = get_logger(__name__)

_SQL_PROMPT_PATH = Path(__file__).parent.parent / "intelligence" / "prompts" / "sql_system.md"

# Allowlist: only analytics schema views
_ALLOWED_SCHEMA = "analytics"
_SELECT_ONLY_RE = re.compile(
    r"^\s*(SELECT|WITH)\b", re.IGNORECASE | re.DOTALL
)
_DANGEROUS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|EXECUTE|CALL|COPY)\b",
    re.IGNORECASE,
)
_TABLE_REF_RE = re.compile(r"\bFROM\s+(\w+)\.(\w+)", re.IGNORECASE)
_TABLE_REF2_RE = re.compile(r"\bJOIN\s+(\w+)\.(\w+)", re.IGNORECASE)


class _SqlOutput:
    """Minimal Pydantic-compatible output for SQL agent response."""

    sql: str = ""
    explanation: str = ""

    def __init__(self, sql: str = "", explanation: str = "") -> None:
        self.sql = sql
        self.explanation = explanation


def _validate_sql(sql: str) -> str | None:
    """Return error string if SQL fails safety checks, else None."""
    sql_stripped = sql.strip()
    if not _SELECT_ONLY_RE.match(sql_stripped):
        return "Only SELECT queries are allowed."
    if _DANGEROUS_RE.search(sql_stripped):
        return "Query contains a disallowed statement."
    # Check all table references are in analytics schema
    all_refs = _TABLE_REF_RE.findall(sql_stripped) + _TABLE_REF2_RE.findall(sql_stripped)
    for schema, _table in all_refs:
        if schema.lower() != _ALLOWED_SCHEMA:
            return f"Table reference to schema '{schema}' is not allowed. Use only analytics.*."
    return None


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
            return QueryResult(template=None, rows=[], total=0, meta={"error": "SQL agent disabled"}).model_dump()
        if not self._runtime.is_configured("sql"):
            raise LLMNotConfiguredError("SQL agent")

        sys_prompt = _SQL_PROMPT_PATH.read_text(encoding="utf-8")
        retries = max(1, self._settings.LLM_SCHEMA_RETRIES)
        last_error: str = ""

        for attempt in range(retries + 1):
            user_prompt = question
            if last_error:
                user_prompt = f"{question}\n\nPrevious SQL error: {last_error}"

            from pydantic import BaseModel as _B  # local import to avoid circular

            class SqlOutput(_B):
                sql: str
                explanation: str = ""

            task: AgentTask[SqlOutput] = AgentTask(
                agent="sql",
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                output_type=SqlOutput,
                timeout_s=self._settings.LLM_TIMEOUT_S,
                schema_retries=0,
            )
            agent_run = await self._runtime.run(task, business_id, run_id=run_id or uuid.uuid4())
            raw_sql = agent_run.output.sql.strip()

            err = _validate_sql(raw_sql)
            if err:
                last_error = err
                log.warning("sql_agent.invalid", attempt=attempt, error=err)
                if attempt >= retries:
                    return QueryResult(
                        template=None, rows=[], total=0, meta={"error": err, "sql": raw_sql}
                    ).model_dump()
                continue

            # Execute with business_id RLS variable and row cap
            try:
                self._db.execute(
                    text("SET LOCAL app.business_id = :bid"), {"bid": str(business_id)}
                )
                t0 = time.perf_counter()
                result = self._db.execute(
                    text(f"{raw_sql} LIMIT {self._settings.SQL_AGENT_MAX_ROWS}")
                )
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                rows = [dict(r._mapping) for r in result]
                truncated = len(rows) >= self._settings.SQL_AGENT_MAX_ROWS

                return QueryResult(
                    template=None,
                    rows=rows,
                    total=len(rows),
                    truncated=truncated,
                    meta={
                        "sql": raw_sql,
                        "explanation": agent_run.output.explanation,
                        "elapsed_ms": elapsed_ms,
                    },
                ).model_dump()
            except Exception as exc:
                last_error = str(exc)
                log.warning("sql_agent.exec_error", attempt=attempt, error=last_error)
                if attempt >= retries:
                    return QueryResult(
                        template=None, rows=[], total=0,
                        meta={"error": last_error, "sql": raw_sql}
                    ).model_dump()

        return QueryResult(template=None, rows=[], total=0, meta={"error": "Max retries exceeded"}).model_dump()
