"""Exports API: GET /firms/{firm_id}/export?format=csv|pdf&type=..."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.exports.csv_export import CsvExportService
from app.modules.exports.pdf_export import PdfExportService

router = APIRouter(prefix="/api/v1/firms/{firm_id}", tags=["exports"])


@router.get("/export")
def export_data(
    firm_id: UUID,
    request: Request,
    format: str = "csv",
    type: str = "transactions",
    from_date: str | None = None,
    to_date: str | None = None,
    principal: Principal = Depends(get_current_principal),
) -> Response:
    """Download data as CSV or PDF.

    ``type`` = ``transactions`` | ``balances``
    ``format`` = ``csv`` | ``pdf``
    """
    if format not in ("csv", "pdf"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="format must be csv or pdf")
    if type not in ("transactions", "balances"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="type must be transactions or balances")

    db = request.state.db
    settings = request.app.state.container.settings

    # Parse optional date params
    fd: date | None = None
    td: date | None = None
    try:
        if from_date:
            fd = date.fromisoformat(from_date)
        if to_date:
            td = date.fromisoformat(to_date)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid date format. Use YYYY-MM-DD.")

    if format == "csv":
        svc = CsvExportService(db, settings)
        if type == "transactions":
            content = svc.export_transactions(principal.business_id, firm_id, fd, td)
        else:
            content = svc.export_balances(principal.business_id, firm_id)
        filename = f"ledgerflow_{type}_{date.today().isoformat()}.csv"
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8-sig",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # PDF
    svc_pdf = PdfExportService(db, settings)
    if type == "transactions":
        content_pdf = svc_pdf.export_transactions(principal.business_id, firm_id, fd, td)
    else:
        content_pdf = svc_pdf.export_balances(principal.business_id, firm_id)
    filename_pdf = f"ledgerflow_{type}_{date.today().isoformat()}.pdf"
    return Response(
        content=content_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename_pdf}"'},
    )
