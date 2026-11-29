"""Template query service: deterministic SQL queries by name.

No LLM. No floats. All results in integer paise / base units.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.queries.schemas import QueryResult

# ---------------------------------------------------------------------------
# Template registry
# ---------------------------------------------------------------------------

TEMPLATES: dict[str, str] = {
    # Party balance (AR/AP)
    "PARTY_BALANCE": """
        SELECT
            p.id::text        AS party_id,
            p.name            AS party_name,
            p.locality        AS locality,
            COALESCE(SUM(le.amount_signed), 0)::bigint AS balance_paise
        FROM party p
        LEFT JOIN ledger_entry le ON le.party_id = p.id
            AND le.business_id = :business_id
            AND le.firm_id = :firm_id
        WHERE p.business_id = :business_id
          AND p.is_active = TRUE
        GROUP BY p.id, p.name, p.locality
        ORDER BY ABS(COALESCE(SUM(le.amount_signed), 0)) DESC, p.name
        LIMIT :max_rows
    """,
    # Party statement (mini ledger)
    "PARTY_STATEMENT": """
        SELECT
            t.txn_no,
            t.confirmed_at::date::text                       AS txn_date,
            t.kind,
            le.amount_signed::bigint                         AS amount_paise,
            SUM(le.amount_signed) OVER (
                PARTITION BY le.party_id
                ORDER BY t.confirmed_at, t.id, le.created_at, le.id
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            )::bigint                                        AS running_balance_paise,
            t.note AS notes
        FROM ledger_entry le
        JOIN "transaction" t ON t.id = le.transaction_id
        WHERE le.business_id = :business_id
          AND le.firm_id = :firm_id
          AND le.party_id = :party_id
        ORDER BY t.confirmed_at DESC, t.id DESC, le.created_at DESC, le.id DESC
        LIMIT :max_rows
    """,
    # Stock levels
    "STOCK_LEVEL": """
        SELECT
            p.id::text   AS product_id,
            p.name       AS product_name,
            CASE p.dimension
                WHEN 'MASS' THEN 'g'
                WHEN 'VOLUME' THEN 'ml'
                ELSE 'piece'
            END AS unit,
            COALESCE(SUM(sm.qty_base_signed), 0)::bigint AS quantity_base
        FROM product p
        LEFT JOIN stock_movement sm ON sm.product_id = p.id
            AND sm.business_id = :business_id
            AND sm.firm_id = :firm_id
        WHERE p.business_id = :business_id
          AND p.is_active = TRUE
        GROUP BY p.id, p.name, p.dimension
        ORDER BY p.name
        LIMIT :max_rows
    """,
    # Low-stock items (below threshold)
    "LOW_STOCK": """
        SELECT
            p.id::text   AS product_id,
            p.name       AS product_name,
            CASE p.dimension
                WHEN 'MASS' THEN 'g'
                WHEN 'VOLUME' THEN 'ml'
                ELSE 'piece'
            END AS unit,
            COALESCE(SUM(sm.qty_base_signed), 0)::bigint AS quantity_base,
            p.reorder_level_base::bigint AS threshold_base
        FROM product p
        LEFT JOIN stock_movement sm ON sm.product_id = p.id
            AND sm.business_id = :business_id
            AND sm.firm_id = :firm_id
        WHERE p.business_id = :business_id
          AND p.is_active = TRUE
        GROUP BY p.id, p.name, p.dimension, p.reorder_level_base
        HAVING COALESCE(SUM(sm.qty_base_signed), 0) <= p.reorder_level_base
        ORDER BY quantity_base ASC
        LIMIT :max_rows
    """,
    # Daily sales summary
    "SALES_SUMMARY": """
        SELECT
            t.confirmed_at::date::text            AS date,
            SUM(t.total_paise)::bigint            AS total_amount_paise,
            COUNT(*)::int                         AS txn_count
        FROM "transaction" t
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND t.kind IN ('SALE', 'SALE_RETURN')
          AND t.status != 'REVERSED'
          AND t.confirmed_at::date >= :from_date
          AND t.confirmed_at::date <= :to_date
        GROUP BY t.confirmed_at::date
        ORDER BY t.confirmed_at::date DESC
        LIMIT :max_rows
    """,
    # Daily purchase summary
    "PURCHASE_SUMMARY": """
        SELECT
            t.confirmed_at::date::text            AS date,
            SUM(t.total_paise)::bigint            AS total_amount_paise,
            COUNT(*)::int                         AS txn_count
        FROM "transaction" t
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND t.kind IN ('PURCHASE', 'PURCHASE_RETURN')
          AND t.status != 'REVERSED'
          AND t.confirmed_at::date >= :from_date
          AND t.confirmed_at::date <= :to_date
        GROUP BY t.confirmed_at::date
        ORDER BY t.confirmed_at::date DESC
        LIMIT :max_rows
    """,
    # Top debtors (customers who owe us)
    "TOP_DEBTORS": """
        SELECT
            p.id::text   AS party_id,
            p.name       AS party_name,
            p.locality   AS locality,
            COALESCE(SUM(le.amount_signed), 0)::bigint AS balance_paise
        FROM party p
        JOIN ledger_entry le ON le.party_id = p.id
            AND le.business_id = :business_id
            AND le.firm_id = :firm_id
        WHERE p.business_id = :business_id
          AND p.kind = 'CUSTOMER'
          AND p.is_active = TRUE
        GROUP BY p.id, p.name, p.locality
        HAVING COALESCE(SUM(le.amount_signed), 0) > 0
        ORDER BY balance_paise DESC, p.name
        LIMIT :max_rows
    """,
    # Supplier dues (amounts we owe suppliers)
    "SUPPLIER_DUES": """
        SELECT
            p.id::text   AS party_id,
            p.name       AS party_name,
            p.locality   AS locality,
            COALESCE(SUM(le.amount_signed), 0)::bigint AS balance_paise
        FROM party p
        JOIN ledger_entry le ON le.party_id = p.id
            AND le.business_id = :business_id
            AND le.firm_id = :firm_id
        WHERE p.business_id = :business_id
          AND p.kind = 'SUPPLIER'
          AND p.is_active = TRUE
        GROUP BY p.id, p.name, p.locality
        HAVING COALESCE(SUM(le.amount_signed), 0) < 0
        ORDER BY balance_paise ASC, p.name
        LIMIT :max_rows
    """,
    # Transaction search by keyword or date range
    "TXN_SEARCH": """
        SELECT
            t.id::text          AS txn_id,
            t.txn_no,
            t.confirmed_at::date::text AS txn_date,
            t.kind,
            p.name              AS party_name,
            t.total_paise::bigint AS amount_paise,
            t.note AS notes
        FROM "transaction" t
        LEFT JOIN party p ON p.id = t.party_id
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND t.confirmed_at::date >= :from_date
          AND t.confirmed_at::date <= :to_date
          AND (:kind = '' OR t.kind = :kind)
        ORDER BY t.confirmed_at DESC, t.id DESC
        LIMIT :max_rows
    """,
}

# Default date ranges used when caller omits them
_DEFAULT_FROM = date(2000, 1, 1)
_DEFAULT_TO = date(2099, 12, 31)


class TemplateQueryService:
    """Execute named template queries against the operational schema.

    Injected via container; never touches LLM or analytics schema.
    """

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._max_rows = settings.SQL_AGENT_MAX_ROWS

    # ------------------------------------------------------------------
    # Public interface (matches QueryExecutorPort.run_template)
    # ------------------------------------------------------------------

    def run_template(
        self, business_id: UUID, firm_id: UUID, template: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Execute a named template query and return a QueryResult dict."""
        sql = TEMPLATES.get(template)
        if sql is None:
            return QueryResult(
                template=template, rows=[], total=0, meta={"error": f"Unknown template: {template}"}
            ).model_dump()

        bind = self._build_binds(template, business_id, firm_id, params)
        rows_raw = self._db.execute(text(sql), bind).mappings().all()
        rows = [dict(r) for r in rows_raw]
        truncated = len(rows) >= self._max_rows

        return QueryResult(
            template=template,
            rows=rows,
            total=len(rows),
            truncated=truncated,
        ).model_dump()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_binds(
        self,
        template: str,
        business_id: UUID,
        firm_id: UUID,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Merge default binds with caller-supplied params."""
        bind: dict[str, Any] = {
            "business_id": business_id,
            "firm_id": firm_id,
            "max_rows": self._max_rows,
        }
        # Date range params
        bind["from_date"] = self._parse_date(params.get("from_date", _DEFAULT_FROM))
        bind["to_date"] = self._parse_date(params.get("to_date", _DEFAULT_TO))
        # Optional party_id
        if "party_id" in params:
            bind["party_id"] = UUID(str(params["party_id"]))
        # Optional kind filter (TXN_SEARCH)
        bind["kind"] = str(params.get("kind") or "")
        return bind

    @staticmethod
    def _parse_date(value: Any) -> date:
        """Normalize ISO date strings and date values to PostgreSQL date binds."""
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value))
        except ValueError as exc:
            raise ValueError(f"Invalid date parameter: {value!r}") from exc
