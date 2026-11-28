"""PDF export service using ReportLab.

Generates simple but professional transaction statements and balance sheets.
Falls back to a plain text error page if reportlab is not installed.
"""

from __future__ import annotations

import io
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger(__name__)

# ReportLab is an optional dep — guard the import
try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    _HAS_REPORTLAB = True
except ImportError:
    _HAS_REPORTLAB = False


def _fmt_inr(paise: int) -> str:
    rupees = paise / 100
    return f"\u20b9{rupees:,.2f}"


class PdfExportService:
    """Generate PDF files using ReportLab."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._max = settings.SQL_AGENT_MAX_ROWS

    def is_available(self) -> bool:
        return _HAS_REPORTLAB

    # ------------------------------------------------------------------

    def export_transactions(
        self,
        business_id: UUID,
        firm_id: UUID,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> bytes:
        """Return PDF bytes for transaction list."""
        if not _HAS_REPORTLAB:
            return b"%PDF-1.4\n% reportlab not installed"

        fd = from_date or date(2000, 1, 1)
        td = to_date or date(2099, 12, 31)
        rows = self._db.execute(
            text("""
                SELECT t.txn_no, t.txn_date::text, t.kind,
                       COALESCE(p.name, '-') AS party_name,
                       t.amount_paise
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

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
        styles = getSampleStyleSheet()
        story: list[Any] = [
            Paragraph("LedgerFlow — Transaction Report", styles["Title"]),
            Paragraph(f"Period: {fd} to {td}", styles["Normal"]),
            Spacer(1, 0.5*cm),
        ]
        table_data = [["Txn No", "Date", "Type", "Party", "Amount"]]
        for r in rows:
            table_data.append([r["txn_no"], r["txn_date"], r["kind"], r["party_name"], _fmt_inr(r["amount_paise"])])

        t = Table(table_data, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
            ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
            ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",   (0, 0), (-1, -1), 9),
            ("GRID",       (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("ALIGN",      (4, 0), (4, -1), "RIGHT"),
        ]))
        story.append(t)
        doc.build(story)
        return buf.getvalue()

    def export_balances(self, business_id: UUID, firm_id: UUID) -> bytes:
        """Return PDF balance sheet."""
        if not _HAS_REPORTLAB:
            return b"%PDF-1.4\n% reportlab not installed"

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
                HAVING COALESCE(SUM(le.amount_paise), 0) != 0
                ORDER BY ABS(COALESCE(SUM(le.amount_paise), 0)) DESC
                LIMIT :lim
            """),
            {"bid": business_id, "fid": firm_id, "lim": self._max},
        ).mappings().all()

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
        styles = getSampleStyleSheet()
        story: list[Any] = [
            Paragraph("LedgerFlow — Balance Sheet", styles["Title"]),
            Spacer(1, 0.5*cm),
        ]
        table_data = [["Party", "Locality", "Type", "Balance"]]
        for r in rows:
            bal = r["balance_paise"]
            label = _fmt_inr(abs(bal))
            if bal < 0:
                label = f"{label} (To Receive)"
            elif bal > 0:
                label = f"{label} (To Pay)"
            table_data.append([r["party_name"], r["locality"] or "", r["kind"], label])

        t = Table(table_data, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
            ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
            ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE",   (0, 0), (-1, -1), 9),
            ("GRID",       (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("ALIGN",      (3, 0), (3, -1), "RIGHT"),
        ]))
        story.append(t)
        doc.build(story)
        return buf.getvalue()
