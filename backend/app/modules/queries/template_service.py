"""Template query service: deterministic SQL queries by name.

No LLM. No floats. All results in integer paise / base units.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.queries.schemas import QueryResult

# ---------------------------------------------------------------------------
# Template registry
# ---------------------------------------------------------------------------

_STOCK_PRICE_JOINS = """
        LEFT JOIN LATERAL (
            SELECT tl.rate_paise, tl.rate_unit
            FROM transaction_line tl JOIN "transaction" t ON t.id = tl.transaction_id
            WHERE tl.product_id = p.id AND t.business_id = :business_id
              AND t.firm_id = :firm_id AND t.kind = 'PURCHASE' AND t.status = 'POSTED'
            ORDER BY t.confirmed_at DESC, t.id DESC, tl.line_no DESC LIMIT 1
        ) pur ON TRUE
        LEFT JOIN LATERAL (
            SELECT tl.rate_paise, tl.rate_unit
            FROM transaction_line tl JOIN "transaction" t ON t.id = tl.transaction_id
            WHERE tl.product_id = p.id AND t.business_id = :business_id
              AND t.firm_id = :firm_id AND t.kind = 'SALE' AND t.status = 'POSTED'
            ORDER BY t.confirmed_at DESC, t.id DESC, tl.line_no DESC LIMIT 1
        ) sal ON TRUE
"""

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
          AND (CAST(:party_id AS uuid) IS NULL OR p.id = CAST(:party_id AS uuid))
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
    "STOCK_LEVEL": f"""
        SELECT
            p.id::text   AS product_id,
            p.name       AS product_name,
            CASE p.dimension
                WHEN 'MASS' THEN 'g'
                WHEN 'VOLUME' THEN 'ml'
                ELSE 'piece'
            END AS unit,
            COALESCE(SUM(sm.qty_base_signed), 0)::bigint AS quantity_base,
            p.category,
            p.reorder_level_base::bigint AS threshold_base,
            p.reference_purchase_paise, p.reference_sale_paise,
            p.reference_price_unit, p.reference_price_source,
            pur.rate_paise AS last_purchase_rate_paise,
            pur.rate_unit AS last_purchase_rate_unit,
            sal.rate_paise AS last_sale_rate_paise,
            sal.rate_unit AS last_sale_rate_unit
        FROM product p
        LEFT JOIN stock_movement sm ON sm.product_id = p.id
            AND sm.business_id = :business_id
            AND sm.firm_id = :firm_id
        {_STOCK_PRICE_JOINS}
        WHERE p.business_id = :business_id
          AND p.is_active = TRUE
          AND (CAST(:product_id AS uuid) IS NULL OR p.id = CAST(:product_id AS uuid))
        GROUP BY p.id, p.name, p.dimension, p.category, p.reorder_level_base,
                 p.reference_purchase_paise, p.reference_sale_paise,
                 p.reference_price_unit, p.reference_price_source,
                 pur.rate_paise, pur.rate_unit, sal.rate_paise, sal.rate_unit
        ORDER BY p.name
        LIMIT :max_rows
    """,
    # Low-stock items (below threshold)
    "LOW_STOCK": f"""
        SELECT
            p.id::text   AS product_id,
            p.name       AS product_name,
            CASE p.dimension
                WHEN 'MASS' THEN 'g'
                WHEN 'VOLUME' THEN 'ml'
                ELSE 'piece'
            END AS unit,
            COALESCE(SUM(sm.qty_base_signed), 0)::bigint AS quantity_base,
            p.reorder_level_base::bigint AS threshold_base,
            p.category, p.reference_purchase_paise, p.reference_sale_paise,
            p.reference_price_unit, p.reference_price_source,
            pur.rate_paise AS last_purchase_rate_paise,
            pur.rate_unit AS last_purchase_rate_unit,
            sal.rate_paise AS last_sale_rate_paise,
            sal.rate_unit AS last_sale_rate_unit
        FROM product p
        LEFT JOIN stock_movement sm ON sm.product_id = p.id
            AND sm.business_id = :business_id
            AND sm.firm_id = :firm_id
        {_STOCK_PRICE_JOINS}
        WHERE p.business_id = :business_id
          AND p.is_active = TRUE
          AND (CAST(:product_id AS uuid) IS NULL OR p.id = CAST(:product_id AS uuid))
        GROUP BY p.id, p.name, p.dimension, p.reorder_level_base, p.category,
                 p.reference_purchase_paise, p.reference_sale_paise,
                 p.reference_price_unit, p.reference_price_source,
                 pur.rate_paise, pur.rate_unit, sal.rate_paise, sal.rate_unit
        HAVING COALESCE(SUM(sm.qty_base_signed), 0) <= p.reorder_level_base
        ORDER BY quantity_base ASC
        LIMIT :max_rows
    """,
    # Daily sales summary
    "SALES_SUMMARY": """
        SELECT
            timezone(:timezone, t.confirmed_at)::date::text AS date,
            SUM(CASE WHEN t.kind = 'SALE'
                          OR (t.kind = 'REVERSAL' AND original.kind = 'SALE_RETURN')
                     THEN t.total_paise ELSE -t.total_paise END)::bigint AS total_amount_paise,
            COUNT(*) FILTER (WHERE t.kind IN ('SALE', 'SALE_RETURN'))::int AS txn_count,
            COUNT(*) FILTER (WHERE t.kind = 'REVERSAL')::int AS reversal_count
        FROM "transaction" t
        LEFT JOIN "transaction" original ON original.id = t.reverses_txn_id
            AND original.business_id = t.business_id AND original.firm_id = t.firm_id
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND (t.kind IN ('SALE', 'SALE_RETURN') OR
               (t.kind = 'REVERSAL' AND original.kind IN ('SALE', 'SALE_RETURN')))
          AND t.status IN ('POSTED', 'REVERSED')
          AND timezone(:timezone, t.confirmed_at)::date >= :from_date
          AND timezone(:timezone, t.confirmed_at)::date <= :to_date
        GROUP BY timezone(:timezone, t.confirmed_at)::date
        ORDER BY timezone(:timezone, t.confirmed_at)::date DESC
        LIMIT :max_rows
    """,
    # Daily purchase summary
    "PURCHASE_SUMMARY": """
        SELECT
            timezone(:timezone, t.confirmed_at)::date::text AS date,
            SUM(CASE WHEN t.kind = 'PURCHASE'
                          OR (t.kind = 'REVERSAL' AND original.kind = 'PURCHASE_RETURN')
                     THEN t.total_paise ELSE -t.total_paise END)::bigint AS total_amount_paise,
            COUNT(*) FILTER (WHERE t.kind IN ('PURCHASE', 'PURCHASE_RETURN'))::int AS txn_count,
            COUNT(*) FILTER (WHERE t.kind = 'REVERSAL')::int AS reversal_count
        FROM "transaction" t
        LEFT JOIN "transaction" original ON original.id = t.reverses_txn_id
            AND original.business_id = t.business_id AND original.firm_id = t.firm_id
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND (t.kind IN ('PURCHASE', 'PURCHASE_RETURN') OR
               (t.kind = 'REVERSAL' AND original.kind IN ('PURCHASE', 'PURCHASE_RETURN')))
          AND t.status IN ('POSTED', 'REVERSED')
          AND timezone(:timezone, t.confirmed_at)::date >= :from_date
          AND timezone(:timezone, t.confirmed_at)::date <= :to_date
        GROUP BY timezone(:timezone, t.confirmed_at)::date
        ORDER BY timezone(:timezone, t.confirmed_at)::date DESC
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
          AND p.kind IN ('CUSTOMER', 'BOTH')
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
          AND p.kind IN ('SUPPLIER', 'BOTH')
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
            timezone(:timezone, t.confirmed_at)::date::text AS txn_date,
            t.kind,
            p.name              AS party_name,
            t.total_paise::bigint AS amount_paise,
            t.note AS notes
        FROM "transaction" t
        LEFT JOIN party p ON p.id = t.party_id
        WHERE t.business_id = :business_id
          AND t.firm_id = :firm_id
          AND timezone(:timezone, t.confirmed_at)::date >= :from_date
          AND timezone(:timezone, t.confirmed_at)::date <= :to_date
          AND (:kind = '' OR t.kind = :kind)
          AND (CAST(:party_id AS uuid) IS NULL OR t.party_id = CAST(:party_id AS uuid))
        ORDER BY t.confirmed_at DESC, t.id DESC
        LIMIT :max_rows
    """,
}

# Default date ranges used when caller omits them
_DEFAULT_FROM = date(2000, 1, 1)
_DEFAULT_TO = date(2099, 12, 31)


def _period_bounds(period: str, today: date) -> tuple[date, date]:
    if period == "ALL":
        return _DEFAULT_FROM, _DEFAULT_TO
    if period == "TODAY":
        return today, today
    if period == "YESTERDAY":
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    if period in ("THIS_WEEK", "LAST_WEEK"):
        start = today - timedelta(days=today.weekday())
        if period == "LAST_WEEK":
            start -= timedelta(days=7)
        return start, start + timedelta(days=6)
    if period in ("THIS_MONTH", "LAST_MONTH"):
        current_start = today.replace(day=1)
        if period == "LAST_MONTH":
            end = current_start - timedelta(days=1)
            return end.replace(day=1), end
        next_month = (current_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return current_start, next_month - timedelta(days=1)
    raise ValueError(f"Unknown period: {period}")


class TemplateQueryService:
    """Execute named template queries against the operational schema.

    Injected via container; never touches LLM or analytics schema.
    """

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._max_rows = settings.SQL_AGENT_MAX_ROWS
        self._timezone = ZoneInfo(settings.APP_TIMEZONE)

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
        meta: dict[str, Any] = {}
        if template in ("SALES_SUMMARY", "PURCHASE_SUMMARY"):
            meta["from_date"] = bind["from_date"].isoformat()
            meta["to_date"] = bind["to_date"].isoformat()
            if not truncated:
                meta["net_total_paise"] = str(sum(int(row["total_amount_paise"]) for row in rows))

        return QueryResult(
            template=template,
            rows=rows,
            total=len(rows),
            truncated=truncated,
            meta=meta,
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
            "timezone": self._timezone.key,
        }
        # Date range params
        period = str(params.get("period", "ALL"))
        start, end = _period_bounds(period, datetime.now(self._timezone).date())
        bind["from_date"] = self._parse_date(params.get("from_date", start))
        bind["to_date"] = self._parse_date(params.get("to_date", end))
        # Optional party_id
        bind["party_id"] = UUID(str(params["party_id"])) if params.get("party_id") else None
        bind["product_id"] = UUID(str(params["product_id"])) if params.get("product_id") else None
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
