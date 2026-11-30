"""Catalogue service: firms, parties, products, packs, alias learning, and match index."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.crypto import FieldCipher
from app.core.errors import DomainError, NotFoundError
from app.db.models import Firm, Party, Product, ProductPack
from app.domain.matching import MatchCandidate
from app.domain.text import normalize
from app.domain.units import (
    GLOBAL_UNITS,
    Dimension,
    PackCode,
    PackDef,
    ProductUnits,
    allowed_units,
    canonical_unit,
    resolve_unit,
    to_base,
)
from app.domain.validation import ProductInfo
from app.modules.catalogue.match_index import BusinessMatchIndex, MatchIndexCache
from app.modules.catalogue.repository import CatalogueRepository
from app.modules.catalogue.schemas import (
    FirmCreate,
    FirmUpdate,
    FirmView,
    PartyCreate,
    PartyUpdate,
    PartyView,
    ProductCreate,
    ProductPackView,
    ProductUpdate,
    ProductView,
    UnitView,
)


class CatalogueService:
    """Service layer for firms, shared parties, shared products, and matching index."""

    def __init__(
        self,
        db: Session,
        cipher: FieldCipher,
        match_cache: MatchIndexCache,
    ) -> None:
        self._db = db
        self._repo = CatalogueRepository(db)
        self._cipher = cipher
        self._cache = match_cache

    def list_firms(self, business_id: UUID) -> list[FirmView]:
        """List active firms for a business."""
        return [self._firm_view(f) for f in self._repo.list_firms(business_id)]

    def get_firm(self, business_id: UUID, firm_id: UUID) -> FirmView:
        """Fetch a single firm or raise NotFoundError."""
        firm = self._repo.get_firm(business_id, firm_id)
        if firm is None:
            raise NotFoundError("Firm not found.")
        return self._firm_view(firm)

    def create_firm(
        self, business_id: UUID, req: FirmCreate, *, commit: bool = True,
    ) -> FirmView:
        """Create a new firm and bump match index."""
        firm = self._repo.create_firm(business_id, req.name, req.short_code, req.aliases)
        if commit:
            self._db.commit()
            self._cache.bump_version(business_id)
        return self._firm_view(firm)

    def update_firm(self, business_id: UUID, firm_id: UUID, req: FirmUpdate) -> FirmView:
        """Update a firm and bump match index."""
        firm = self._repo.get_firm(business_id, firm_id)
        if firm is None:
            raise NotFoundError("Firm not found.")
        if req.name is not None:
            firm.name = req.name
        if req.aliases is not None:
            firm.aliases = req.aliases
        if req.is_active is not None:
            firm.is_active = req.is_active
        self._db.commit()
        self._cache.bump_version(business_id)
        return self._firm_view(firm)

    def list_parties(
        self, business_id: UUID, q: str | None = None, kind: str | None = None
    ) -> list[PartyView]:
        """List active parties for a business."""
        return [self._party_view(p) for p in self._repo.list_parties(business_id, q=q, kind=kind)]

    def get_party(self, business_id: UUID, party_id: UUID) -> PartyView:
        """Fetch a business-scoped party with its masked contact details."""
        party = self._repo.get_party(business_id, party_id)
        if party is None:
            raise NotFoundError("Party not found.")
        return self._party_view(party)

    def create_party(
        self, business_id: UUID, req: PartyCreate, *, commit: bool = True
    ) -> PartyView:
        """Create a party with encrypted phone/notes."""
        phone = (req.phone or "").strip()
        party = self._repo.create_party(
            business_id=business_id,
            name=req.name,
            kind=req.kind,
            locality=req.locality,
            phone_enc=self._cipher.encrypt(phone) if phone else None,
            phone_last4=phone[-4:] if len(phone) >= 4 else None,
            notes_enc=self._cipher.encrypt(req.notes) if req.notes else None,
            aliases=req.aliases,
        )
        if commit:
            self._db.commit()
            self.invalidate_match_index(business_id)
        else:
            self._db.flush()
        return self._party_view(party)

    def invalidate_match_index(self, business_id: UUID) -> None:
        """Invalidate the index after a deferred catalogue write is committed."""
        self._cache.bump_version(business_id)

    def update_party(self, business_id: UUID, party_id: UUID, req: PartyUpdate) -> PartyView:
        """Update a party and bump match index."""
        party = self._repo.get_party(business_id, party_id)
        if party is None:
            raise NotFoundError("Party not found.")
        if req.name is not None:
            party.name = req.name
        if req.kind is not None:
            party.kind = req.kind
        if req.locality is not None:
            party.locality = req.locality
        if req.phone is not None:
            phone = req.phone.strip()
            party.phone_enc = self._cipher.encrypt(phone) if phone else None
            party.phone_last4 = phone[-4:] if len(phone) >= 4 else None
        if req.is_active is not None:
            party.is_active = req.is_active
        self._db.commit()
        self._cache.bump_version(business_id)
        return self._party_view(party)

    def add_party_alias(self, business_id: UUID, party_id: UUID, alias: str) -> PartyView:
        """Append a new alias to a party and immediately bump match index."""
        party = self._repo.get_party(business_id, party_id)
        if party is None:
            raise NotFoundError("Party not found.")
        cleaned = alias.strip()
        if cleaned and cleaned not in party.aliases:
            party.aliases = [*party.aliases, cleaned]
        self._db.commit()
        self._cache.bump_version(business_id)
        return self._party_view(party)

    def list_products(self, business_id: UUID, q: str | None = None) -> list[ProductView]:
        """List active products with their packs and allowed units."""
        products = self._repo.list_products(business_id, q=q)
        packs_map = self._repo.list_packs_for_products([p.id for p in products])
        return [self._product_view(p, packs_map.get(p.id, [])) for p in products]

    def create_product(
        self, business_id: UUID, req: ProductCreate, *, commit: bool = True
    ) -> ProductView:
        """Create a new product."""
        prod = self._repo.create_product(
            business_id=business_id,
            name=req.name,
            category=req.category,
            dimension=req.dimension,
            display_unit=req.display_unit,
            is_loose=req.is_loose,
            reorder_level_base=req.reorder_level_base,
            aliases=req.aliases,
        )
        if commit:
            self._db.commit()
            self.invalidate_match_index(business_id)
        else:
            self._db.flush()
        return self._product_view(prod, [])

    def update_product(
        self, business_id: UUID, product_id: UUID, req: ProductUpdate
    ) -> ProductView:
        """Update a product."""
        prod = self._repo.get_product(business_id, product_id)
        if prod is None:
            raise NotFoundError("Product not found.")
        if req.name is not None:
            prod.name = req.name
        if req.category is not None:
            prod.category = req.category
        if req.is_loose is not None:
            prod.is_loose = req.is_loose
        if req.reorder_level_base is not None:
            prod.reorder_level_base = req.reorder_level_base
        if req.is_active is not None:
            prod.is_active = req.is_active
        self._db.commit()
        self._cache.bump_version(business_id)
        packs = self._repo.list_packs_for_products([prod.id]).get(prod.id, [])
        return self._product_view(prod, packs)

    def add_product_alias(self, business_id: UUID, product_id: UUID, alias: str) -> ProductView:
        """Append a new alias to a product and immediately bump match index."""
        prod = self._repo.get_product(business_id, product_id)
        if prod is None:
            raise NotFoundError("Product not found.")
        cleaned = alias.strip()
        if cleaned and cleaned not in prod.aliases:
            prod.aliases = [*prod.aliases, cleaned]
        self._db.commit()
        self._cache.bump_version(business_id)
        packs = self._repo.list_packs_for_products([prod.id]).get(prod.id, [])
        return self._product_view(prod, packs)

    def upsert_product_pack(
        self, business_id: UUID, product_id: UUID, pack_code: str, size: str, unit: str
    ) -> ProductView:
        """Set or update a pack size for a product."""
        prod = self._repo.get_product(business_id, product_id)
        if prod is None:
            raise NotFoundError("Product not found.")
        canon = canonical_unit(pack_code)
        if canon not in PackCode.__members__:
            raise DomainError("UNIT_UNKNOWN", f"Unknown pack code: {pack_code}")
        p_units = ProductUnits(dimension=Dimension(prod.dimension), display_unit=prod.display_unit)
        resolved = resolve_unit(unit, p_units)
        size_base = to_base(Decimal(size), resolved)
        self._repo.upsert_pack(prod.id, canon, size_base)
        self._db.commit()
        self._cache.bump_version(business_id)
        packs = self._repo.list_packs_for_products([prod.id]).get(prod.id, [])
        return self._product_view(prod, packs)

    def list_global_units(self) -> list[UnitView]:
        """Return all global unit definitions."""
        return [
            UnitView(
                code=u.code,
                dimension=u.dimension.value,
                factor_to_base=u.factor_to_base,
                aliases=list(u.aliases),
            )
            for u in GLOBAL_UNITS.values()
        ]

    def get_match_index(self, business_id: UUID) -> BusinessMatchIndex:
        """Return cached BusinessMatchIndex or build from DB."""
        cached = self._cache.get(business_id)
        if cached is not None:
            return cached

        firms = tuple(
            MatchCandidate(
                id=f.id,
                label=f.name,
                keys=(f.name, f.short_code, *f.aliases),
            )
            for f in self._repo.list_firms(business_id)
        )
        parties = tuple(
            MatchCandidate(
                id=p.id,
                label=f"{p.name} ({p.locality})" if p.locality else p.name,
                keys=(p.name, *p.aliases),
                disambiguator=self._party_disambiguator(p),
            )
            for p in self._repo.list_parties(business_id)
        )
        products = tuple(
            MatchCandidate(
                id=pr.id,
                label=pr.name,
                keys=(pr.name, *(normalize(a) for a in pr.aliases)),
                disambiguator=pr.category,
            )
            for pr in self._repo.list_products(business_id)
        )
        return self._cache.put(business_id, firms, parties, products)

    def load_product_infos(self, business_id: UUID) -> dict[UUID, ProductInfo]:
        """Load active ProductInfo map for validation."""
        products = self._repo.list_products(business_id)
        packs_map = self._repo.list_packs_for_products([p.id for p in products])
        result: dict[UUID, ProductInfo] = {}
        for pr in products:
            p_defs = tuple(
                PackDef(code=PackCode(pk.pack_code), size_base=pk.size_base)
                for pk in packs_map.get(pr.id, [])
            )
            result[pr.id] = ProductInfo(
                id=pr.id,
                name=pr.name,
                units=ProductUnits(
                    dimension=Dimension(pr.dimension),
                    display_unit=pr.display_unit,
                    packs=p_defs,
                ),
            )
        return result

    def party_exists(self, business_id: UUID, party_id: UUID) -> bool:
        """Check whether an active party exists in the business."""
        p = self._repo.get_party(business_id, party_id)
        return p is not None and p.is_active

    @staticmethod
    def _party_disambiguator(p: Party) -> str | None:
        parts: list[str] = []
        if p.locality:
            parts.append(p.locality)
        if p.phone_last4:
            parts.append(f"...{p.phone_last4}")
        return " · ".join(parts) if parts else None

    @staticmethod
    def _firm_view(f: Firm) -> FirmView:
        return FirmView(
            id=f.id,
            name=f.name,
            short_code=f.short_code,
            aliases=list(f.aliases),
            is_active=f.is_active,
        )

    @staticmethod
    def _party_view(p: Party) -> PartyView:
        return PartyView(
            id=p.id,
            name=p.name,
            kind=p.kind,
            aliases=list(p.aliases),
            locality=p.locality,
            phone_last4=p.phone_last4,
            is_active=p.is_active,
        )

    @staticmethod
    def _product_view(pr: Product, packs: list[ProductPack]) -> ProductView:
        p_units = ProductUnits(
            dimension=Dimension(pr.dimension),
            display_unit=pr.display_unit,
            packs=tuple(PackDef(code=PackCode(pk.pack_code), size_base=pk.size_base) for pk in packs),
        )
        return ProductView(
            id=pr.id,
            name=pr.name,
            aliases=list(pr.aliases),
            category=pr.category,
            dimension=pr.dimension,
            display_unit=pr.display_unit,
            is_loose=pr.is_loose,
            reorder_level_base=pr.reorder_level_base,
            is_active=pr.is_active,
            packs=[ProductPackView(pack_code=pk.pack_code, size_base=pk.size_base) for pk in packs],
            allowed_units=allowed_units(p_units),
        )
