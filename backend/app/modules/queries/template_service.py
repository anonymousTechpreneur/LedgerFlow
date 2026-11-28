"""Template query service: deterministic SQL queries by name.

No LLM. No floats. All results in integer paise / base units.
"""

from __future__ import annotations

from datetime import date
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
            COALESCE(SUM(le.amount_paise), 0)::bigint AS balance_paise
        FROM parties p
        LEFT JOIN ledger_entries le ON le.party_id = p.id
            AND le.business_id = :business_id
            AND le.firm_id = :firm_id
            AND le.voided_at IS NULL
        WHERE p.business_id = :business_id
          AND p.firm_id = :firm_id
          AND p.deleted_at IS NULL
        GROUP BY p.id, p.name, p.locality
        ORDER BY ABS(COALESCE(SUM(le.amount_paise), 0)) DESC
        LIMIT :max_rows
    """,
    # Party statement (mini ledger)
    "PARTY_STATEMENT": """
        SELECT
            t.txn_no,
            t.txn_date::text                                 AS txn_date,
            t.kind,
            le.amount_paise::bigint                          AS amount_paise,
            SUM(le.amount_paise) OVER (
                PARTITION BY le.party_id ORDER BY t.txn_date, t.id
            )::bigint                                        AS running_balance_paise,
            t.notes
        FROM ledger_entries le
        JOIN transactions t ON t.id = le.transaction_id
        WHERE le.business_id = :business_id
          AND le.firm_id = :firm_id
          AND le.party_id = :party_id
          AND le.voided_at IS NULL
        ORDER BY t.txn_date DESC, t.id DESC
        LIMIT :max_rows
    """,
    # Stock levels
    "STOCK_LEVEL": """
        SELECT
            p.id::text   AS product_id,
            p.name       AS product_name,
            p.base_unit  AS unit,
            COALESCE(SUM(sm.delta_base), 0)::bigint AS quantity_base
        FROM products p
        LEFT JOIN stock_movements sm ON sm.product_id = p.id
            AND sm.business_id = :business_id
            AND sm.firm_id = :firm_id
            AND sm.voided_at IS NULL
        WHERE p.business_id = :business_id
          AND p.firm_id = :firm_id
          AND p.deleted_at IS NULL
        GROUP BY p.id, p.name, p.base_unit
        ORDER BY p.name
        LIMIT :max_rows
    """,
    # Low-stock items (below threshold)
    "LOW_STOCK": """
        SELECT
            p.id::text   AS product_id,
            p.name       AS product_name,
            p.base_unit  AS unit,
            COALESCE(SUM(sm.delta_base), 0)::bigint AS quantity_base,
            COALESCE(p.low_stock_threshold, 0)::bigint AS threshold_base
        FROM products p
        LEFT JOIN stock_movements sm ON sm.product_id = p.id
            AND sm.business_id = :business_id
            AND sm.firm_id = :firm_id
            AND sm.voided_at IS NULL
        WHERE p.business_id = :business_id
          AND p.firm_id = :firm_id
          AND p.deleted_at IS NULL
        GROUP BY p.id, p.name, p.base_unit, p.low_stock_threshold
        HAVING COALESCE(SUM(sm.delta_base), 0) <= COALESCE(p.low_stock_threshold, 0)
        ORDER BY quantity_base ASC
        LIMIT :max_rows
    """,
    # Daily sales summary
    "SALES_SUMMARY": """
        SELECT
            t.txn_date::text                      AS date,
            SUM(t.amount_paise)::bigint           AS total_amount_paise,
            COUNT(*)::int                         AS txn_count
        FROM transactions t
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND t.kind IN ('SALE', 'SALE_RETURN')
          AND t.voided_at IS NULL
          AND t.txn_date >= :from_date
          AND t.txn_date <= :to_date
        GROUP BY t.txn_date
        ORDER BY t.txn_date DESC
        LIMIT :max_rows
    """,
    # Daily purchase summary
    "PURCHASE_SUMMARY": """
        SELECT
            t.txn_date::text                      AS date,
            SUM(t.amount_paise)::bigint           AS total_amount_paise,
            COUNT(*)::int                         AS txn_count
        FROM transactions t
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND t.kind IN ('PURCHASE', 'PURCHASE_RETURN')
          AND t.voided_at IS NULL
          AND t.txn_date >= :from_date
          AND t.txn_date <= :to_date
        GROUP BY t.txn_date
        ORDER BY t.txn_date DESC
        LIMIT :max_rows
    """,
    # Top debtors (customers who owe us)
    "TOP_DEBTORS": """
        SELECT
            p.id::text   AS party_id,
            p.name       AS party_name,
            p.locality   AS locality,
            COALESCE(SUM(le.amount_paise), 0)::bigint AS balance_paise
        FROM parties p
        JOIN ledger_entries le ON le.party_id = p.id
            AND le.business_id = :business_id
            AND le.firm_id = :firm_id
            AND le.voided_at IS NULL
        WHERE p.business_id = :business_id
          AND p.firm_id = :firm_id
          AND p.kind = 'CUSTOMER'
          AND p.deleted_at IS NULL
        GROUP BY p.id, p.name, p.locality
        HAVING COALESCE(SUM(le.amount_paise), 0) < 0
        ORDER BY balance_paise ASC
        LIMIT :max_rows
    """,
    # Supplier dues (amounts we owe suppliers)
    "SUPPLIER_DUES": """
        SELECT
            p.id::text   AS party_id,
            p.name       AS party_name,
            p.locality   AS locality,
            COALESCE(SUM(le.amount_paise), 0)::bigint AS balance_paise
        FROM parties p
        JOIN ledger_entries le ON le.party_id = p.id
            AND le.business_id = :business_id
            AND le.firm_id = :firm_id
            AND le.voided_at IS NULL
        WHERE p.business_id = :business_id
          AND p.firm_id = :firm_id
          AND p.kind = 'SUPPLIER'
          AND p.deleted_at IS NULL
        GROUP BY p.id, p.name, p.locality
        HAVING COALESCE(SUM(le.amount_paise), 0) > 0
        ORDER BY balance_paise DESC
        LIMIT :max_rows
    """,
    # Transaction search by keyword or date range
    "TXN_SEARCH": """
        SELECT
            t.id::text          AS txn_id,
            t.txn_no,
            t.txn_date::text    AS txn_date,
            t.kind,
            p.name              AS party_name,
            t.amount_paise::bigint AS amount_paise,
            t.notes
        FROM transactions t
        LEFT JOIN parties p ON p.id = t.party_id
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND t.voided_at IS NULL
          AND t.txn_date >= :from_date
          AND t.txn_date <= :to_date
          AND (:kind IS NULL OR t.kind = :kind)
        ORDER BY t.txn_date DESC, t.id DESC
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
        bind["from_date"] = params.get("from_date", _DEFAULT_FROM)
        bind["to_date"] = params.get("to_date", _DEFAULT_TO)
        # Optional party_id
        if "party_id" in params:
            bind["party_id"] = UUID(str(params["party_id"]))
        # Optional kind filter (TXN_SEARCH)
        bind["kind"] = params.get("kind") or None
        return bind
