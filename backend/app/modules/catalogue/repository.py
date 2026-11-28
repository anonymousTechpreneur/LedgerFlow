"""Catalogue database repository."""

from __future__ import annotations

import uuid
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Firm, FirmCounter, Party, Product, ProductPack


class CatalogueRepository:
    """Data access for firms, parties, products, and product packs."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_firms(self, business_id: UUID, active_only: bool = True) -> list[Firm]:
        """List firms for a business."""
        stmt = select(Firm).where(Firm.business_id == business_id)
        if active_only:
            stmt = stmt.where(Firm.is_active.is_(True))
        return list(self._db.scalars(stmt.order_by(Firm.name)).all())

    def get_firm(self, business_id: UUID, firm_id: UUID) -> Firm | None:
        """Get a firm scoped to business_id."""
        return self._db.scalar(
            select(Firm).where(Firm.id == firm_id, Firm.business_id == business_id)
        )

    def create_firm(
        self, business_id: UUID, name: str, short_code: str, aliases: list[str]
    ) -> Firm:
        """Create a firm and its FirmCounter."""
        firm = Firm(
            id=uuid.uuid4(),
            business_id=business_id,
            name=name,
            short_code=short_code.upper(),
            aliases=aliases,
        )
        self._db.add(firm)
        self._db.flush()
        self._db.add(FirmCounter(firm_id=firm.id, last_txn_no=0))
        self._db.flush()
        return firm

    def list_parties(
        self,
        business_id: UUID,
        q: str | None = None,
        kind: str | None = None,
        active_only: bool = True,
    ) -> list[Party]:
        """List shared parties for a business."""
        stmt = select(Party).where(Party.business_id == business_id)
        if active_only:
            stmt = stmt.where(Party.is_active.is_(True))
        if kind:
            stmt = stmt.where(Party.kind == kind)
        if q:
            stmt = stmt.where(Party.name.ilike(f"%{q}%"))
        return list(self._db.scalars(stmt.order_by(Party.name)).all())

    def get_party(self, business_id: UUID, party_id: UUID) -> Party | None:
        """Get a party scoped to business_id."""
        return self._db.scalar(
            select(Party).where(Party.id == party_id, Party.business_id == business_id)
        )

    def create_party(
        self,
        business_id: UUID,
        name: str,
        kind: str,
        locality: str | None,
        phone_enc: str | None,
        phone_last4: str | None,
        notes_enc: str | None,
        aliases: list[str],
    ) -> Party:
        """Insert a new party."""
        party = Party(
            id=uuid.uuid4(),
            business_id=business_id,
            name=name,
            kind=kind,
            locality=locality,
            phone_enc=phone_enc,
            phone_last4=phone_last4,
            notes_enc=notes_enc,
            aliases=aliases,
        )
        self._db.add(party)
        self._db.flush()
        return party

    def list_products(
        self,
        business_id: UUID,
        q: str | None = None,
        active_only: bool = True,
    ) -> list[Product]:
        """List shared products for a business."""
        stmt = select(Product).where(Product.business_id == business_id)
        if active_only:
            stmt = stmt.where(Product.is_active.is_(True))
        if q:
            stmt = stmt.where(Product.name.ilike(f"%{q}%"))
        return list(self._db.scalars(stmt.order_by(Product.name)).all())

    def get_product(self, business_id: UUID, product_id: UUID) -> Product | None:
        """Get a product scoped to business_id."""
        return self._db.scalar(
            select(Product).where(Product.id == product_id, Product.business_id == business_id)
        )

    def create_product(
        self,
        business_id: UUID,
        name: str,
        category: str | None,
        dimension: str,
        display_unit: str,
        is_loose: bool,
        reorder_level_base: int,
        aliases: list[str],
    ) -> Product:
        """Insert a new product."""
        prod = Product(
            id=uuid.uuid4(),
            business_id=business_id,
            name=name,
            category=category,
            dimension=dimension,
            display_unit=display_unit,
            is_loose=is_loose,
            reorder_level_base=reorder_level_base,
            aliases=aliases,
        )
        self._db.add(prod)
        self._db.flush()
        return prod

    def list_packs_for_products(self, product_ids: list[UUID]) -> dict[UUID, list[ProductPack]]:
        """Load packs grouped by product_id."""
        if not product_ids:
            return {}
        rows = self._db.scalars(
            select(ProductPack).where(ProductPack.product_id.in_(product_ids))
        ).all()
        grouped: dict[UUID, list[ProductPack]] = {pid: [] for pid in product_ids}
        for row in rows:
            grouped.setdefault(row.product_id, []).append(row)
        return grouped

    def upsert_pack(self, product_id: UUID, pack_code: str, size_base: int) -> ProductPack:
        """Insert or update a product pack."""
        code = pack_code.upper()
        existing = self._db.scalar(
            select(ProductPack).where(
                ProductPack.product_id == product_id, ProductPack.pack_code == code
            )
        )
        if existing is not None:
            existing.size_base = size_base
            self._db.flush()
            return existing
        pack = ProductPack(
            id=uuid.uuid4(),
            product_id=product_id,
            pack_code=code,
            size_base=size_base,
        )
        self._db.add(pack)
        self._db.flush()
        return pack
