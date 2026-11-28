"""CSV export service: transactions and party balances."""

from __future__ import annotations

import csv
import io
from datetime import date
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings


class CsvExportService:
    """Generate UTF-8 CSV files from operational data."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._max = settings.SQL_AGENT_MAX_ROWS

    # ------------------------------------------------------------------

    def export_transactions(
        self,
        business_id: UUID,
        firm_id: UUID,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> bytes:
        """Return CSV bytes for transaction list."""
        fd = from_date or date(2000, 1, 1)
        td = to_date or date(2099, 12, 31)
        rows = self._db.execute(
            text("""
                SELECT t.txn_no, t.txn_date::text, t.kind,
                       p.name AS party_name,
                       t.amount_paise, t.notes
                FROM transactions t
                LEFT JOIN parties p ON p.id = t.party_id
                WHERE t.business_id = :bid AND t.firm_id = :fid
                  AND t.voided_at IS NULL
                  AND t.txn_date >= :fd AND t.txn_date <= :td
                ORDER BY t.txn_date DESC, t.id DESC
                LIMIT :lim
            """),
            {"bid": business_id, "fid": firm_id, "fd": fd, "td": td, "lim": self._max},
        ).mappings().all()

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["txn_no", "txn_date", "kind", "party_name", "amount_paise", "notes"])
        writer.writeheader()
        for r in rows:
            writer.writerow(dict(r))
        return buf.getvalue().encode("utf-8-sig")  # BOM for Excel compatibility

    def export_balances(self, business_id: UUID, firm_id: UUID) -> bytes:
        """Return CSV bytes for party balance sheet."""
        rows = self._db.execute(
            text("""
                SELECT p.name AS party_name, p.locality, p.kind,
                       COALESCE(SUM(le.amount_paise), 0)::bigint AS balance_paise
                FROM parties p
                LEFT JOIN ledger_entries le ON le.party_id = p.id
                    AND le.business_id = :bid AND le.firm_id = :fid
                    AND le.voided_at IS NULL
                WHERE p.business_id = :bid AND p.firm_id = :fid
                  AND p.deleted_at IS NULL
                GROUP BY p.id, p.name, p.locality, p.kind
                ORDER BY ABS(COALESCE(SUM(le.amount_paise), 0)) DESC
                LIMIT :lim
            """),
            {"bid": business_id, "fid": firm_id, "lim": self._max},
        ).mappings().all()

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["party_name", "locality", "kind", "balance_paise"])
        writer.writeheader()
        for r in rows:
            writer.writerow(dict(r))
        return buf.getvalue().encode("utf-8-sig")
