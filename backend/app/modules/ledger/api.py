"""Ledger API router."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.catalogue.service import CatalogueService
from app.modules.ledger.read_service import LedgerReadService
from app.modules.ledger.reversal_service import ReversalService
from app.modules.ledger.schemas import (
    DashboardView,
    OpeningBalanceRequest,
    PartyBalanceView,
    PartyStatementView,
    ProductDetailView,
    ReverseRequest,
    StockAdjustmentRequest,
    StockRowView,
    TransactionSummary,
    TransactionView,
)

router = APIRouter(prefix="/api/v1", tags=["ledger"])


def _cat(request: Request) -> CatalogueService:
    c = request.app.state.container
    return CatalogueService(db=request.state.db, cipher=c.cipher, match_cache=c.match_cache)


def get_read_service(request: Request) -> LedgerReadService:
    """Resolve LedgerReadService."""
    c = request.app.state.container
    return LedgerReadService(
        db=request.state.db, catalogue=_cat(request), clock=c.clock,
        allow_negative_with_ack=c.settings.ALLOW_NEGATIVE_STOCK_WITH_ACK,
    )


def get_reversal_service(request: Request) -> ReversalService:
    """Resolve ReversalService."""
    c = request.app.state.container
    return ReversalService(db=request.state.db, clock=c.clock, catalogue=_cat(request))


@router.get("/firms/{firm_id}/dashboard", response_model=DashboardView)
def get_dashboard(
    firm_id: UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    svc: Annotated[LedgerReadService, Depends(get_read_service)],
    day: date | None = None,
) -> DashboardView:
    """Return local-day activity and current balances and stock for a firm."""
    return svc.get_dashboard(principal.business_id, firm_id, day)


@router.get("/firms/{firm_id}/balances", response_model=list[PartyBalanceView])
def list_balances(
    firm_id: UUID,
    kind: str | None = None,
    q: str | None = None,
    sort: str = "due",
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> list[PartyBalanceView]:
    """List per-firm party balances."""
    return svc.list_balances(principal.business_id, firm_id, kind=kind, q=q, sort=sort)


@router.get("/firms/{firm_id}/parties/{party_id}/statement", response_model=PartyStatementView)
def get_statement(
    firm_id: UUID,
    party_id: UUID,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> PartyStatementView:
    """Get party ledger statement."""
    return svc.get_statement(principal.business_id, firm_id, party_id, from_dt=from_dt, to_dt=to_dt)


@router.get("/firms/{firm_id}/inventory", response_model=list[StockRowView])
def list_inventory(
    firm_id: UUID,
    q: str | None = None,
    low: bool = False,
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> list[StockRowView]:
    """List per-firm inventory."""
    return svc.list_inventory(principal.business_id, firm_id, q=q, low_only=low)


@router.get("/firms/{firm_id}/products/{product_id}", response_model=ProductDetailView)
def get_product_detail(
    firm_id: UUID,
    product_id: UUID,
    principal: Annotated[Principal, Depends(get_current_principal)],
    svc: Annotated[LedgerReadService, Depends(get_read_service)],
) -> ProductDetailView:
    """Return a product's firm-scoped stock and price history."""
    return svc.get_product_detail(principal.business_id, firm_id, product_id)


@router.post("/firms/{firm_id}/opening-balances", response_model=TransactionView, status_code=201)
def record_opening_balance(
    firm_id: UUID,
    body: OpeningBalanceRequest,
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> TransactionView:
    """Record an opening balance."""
    return svc.record_opening_balance(principal.business_id, firm_id, principal.user_id, body)


@router.post("/firms/{firm_id}/stock-adjustments", response_model=TransactionView, status_code=201)
def record_stock_adjustment(
    firm_id: UUID,
    body: StockAdjustmentRequest,
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> TransactionView:
    """Record a stock adjustment."""
    return svc.record_stock_adjustment(principal.business_id, firm_id, principal.user_id, body)


@router.get("/firms/{firm_id}/transactions", response_model=list[TransactionSummary])
def list_transactions(
    firm_id: UUID,
    q: str | None = None,
    kind: str | None = None,
    party_id: UUID | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
    limit: int = 50,
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> list[TransactionSummary]:
    """Search and list firm transactions."""
    return svc.list_transactions(
        principal.business_id, firm_id, q=q, kind=kind, party_id=party_id,
        from_dt=from_dt, to_dt=to_dt, limit=limit,
    )


@router.get("/transactions/{txn_id}", response_model=TransactionView)
def get_transaction(
    txn_id: UUID,
    principal: Principal = Depends(get_current_principal),
    svc: LedgerReadService = Depends(get_read_service),
) -> TransactionView:
    """Get transaction detail."""
    return svc.get_transaction(principal.business_id, txn_id)


@router.post("/transactions/{txn_id}/reverse", response_model=TransactionView)
def reverse_transaction(
    txn_id: UUID,
    body: ReverseRequest,
    principal: Principal = Depends(get_current_principal),
    svc: ReversalService = Depends(get_reversal_service),
) -> TransactionView:
    """Reverse a posted transaction."""
    return svc.reverse_transaction(principal.business_id, principal.user_id, txn_id, body.reason)
