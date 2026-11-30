"""Catalogue API router."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.modules.auth.api import get_current_principal
from app.modules.auth.schemas import Principal
from app.modules.catalogue.schemas import (
    AliasAddRequest,
    FirmCreate,
    FirmUpdate,
    FirmView,
    PartyCreate,
    PartyUpdate,
    PartyView,
    ProductCreate,
    ProductPackUpsert,
    ProductUpdate,
    ProductView,
    UnitView,
)
from app.modules.catalogue.service import CatalogueService

router = APIRouter(prefix="/api/v1", tags=["catalogue"])


def get_catalogue_service(request: Request) -> CatalogueService:
    """Resolve CatalogueService from container + request DB session."""
    container = request.app.state.container
    return CatalogueService(
        db=request.state.db,
        cipher=container.cipher,
        match_cache=container.match_cache,
    )


@router.get("/firms", response_model=list[FirmView])
def list_firms(
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> list[FirmView]:
    """List active firms."""
    return svc.list_firms(principal.business_id)


@router.post("/firms", response_model=FirmView, status_code=201)
def create_firm(
    body: FirmCreate,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> FirmView:
    """Create a firm."""
    return svc.create_firm(principal.business_id, body)


@router.patch("/firms/{firm_id}", response_model=FirmView)
def update_firm(
    firm_id: UUID,
    body: FirmUpdate,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> FirmView:
    """Update a firm."""
    return svc.update_firm(principal.business_id, firm_id, body)


@router.get("/parties", response_model=list[PartyView])
def list_parties(
    q: str | None = None,
    kind: str | None = None,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> list[PartyView]:
    """List shared parties."""
    return svc.list_parties(principal.business_id, q=q, kind=kind)


@router.post("/parties", response_model=PartyView, status_code=201)
def create_party(
    body: PartyCreate,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> PartyView:
    """Create a shared party."""
    return svc.create_party(principal.business_id, body)


@router.get("/parties/{party_id}", response_model=PartyView)
def get_party(
    party_id: UUID,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> PartyView:
    """Fetch a party in the current business."""
    return svc.get_party(principal.business_id, party_id)


@router.patch("/parties/{party_id}", response_model=PartyView)
def update_party(
    party_id: UUID,
    body: PartyUpdate,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> PartyView:
    """Update a shared party."""
    return svc.update_party(principal.business_id, party_id, body)


@router.post("/parties/{party_id}/aliases", response_model=PartyView)
def add_party_alias(
    party_id: UUID,
    body: AliasAddRequest,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> PartyView:
    """Add an alias to a party."""
    return svc.add_party_alias(principal.business_id, party_id, body.alias)


@router.get("/products", response_model=list[ProductView])
def list_products(
    q: str | None = None,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> list[ProductView]:
    """List shared products."""
    return svc.list_products(principal.business_id, q=q)


@router.post("/products", response_model=ProductView, status_code=201)
def create_product(
    body: ProductCreate,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> ProductView:
    """Create a shared product."""
    return svc.create_product(principal.business_id, body)


@router.patch("/products/{product_id}", response_model=ProductView)
def update_product(
    product_id: UUID,
    body: ProductUpdate,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> ProductView:
    """Update a shared product."""
    return svc.update_product(principal.business_id, product_id, body)


@router.post("/products/{product_id}/aliases", response_model=ProductView)
def add_product_alias(
    product_id: UUID,
    body: AliasAddRequest,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> ProductView:
    """Add an alias to a product."""
    return svc.add_product_alias(principal.business_id, product_id, body.alias)


@router.put("/products/{product_id}/packs/{pack_code}", response_model=ProductView)
def upsert_product_pack(
    product_id: UUID,
    pack_code: str,
    body: ProductPackUpsert,
    principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> ProductView:
    """Set or update a pack size for a product."""
    return svc.upsert_product_pack(principal.business_id, product_id, pack_code, body.size, body.unit)


@router.get("/units", response_model=list[UnitView])
def list_units(
    _principal: Principal = Depends(get_current_principal),
    svc: CatalogueService = Depends(get_catalogue_service),
) -> list[UnitView]:
    """List global units."""
    return svc.list_global_units()
