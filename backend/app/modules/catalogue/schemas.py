"""Catalogue DTOs for firms, parties, products, packs, and global units."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class FirmView(BaseModel):
    """Public firm DTO."""

    id: UUID
    name: str
    short_code: str
    aliases: list[str]
    is_active: bool


class FirmCreate(BaseModel):
    """Create a firm."""

    name: str = Field(min_length=1, max_length=120)
    short_code: str = Field(min_length=1, max_length=12)
    aliases: list[str] = Field(default_factory=list)


class FirmUpdate(BaseModel):
    """Update a firm."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    aliases: list[str] | None = None
    is_active: bool | None = None


class PartyView(BaseModel):
    """Public party DTO (phone masked to last 4 digits)."""

    id: UUID
    name: str
    kind: str
    aliases: list[str]
    locality: str | None
    phone_last4: str | None
    is_active: bool


class PartyCreate(BaseModel):
    """Create a party."""

    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(pattern="^(CUSTOMER|SUPPLIER|BOTH)$")
    locality: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=500)
    aliases: list[str] = Field(default_factory=list)


class PartyUpdate(BaseModel):
    """Update a party."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: str | None = Field(default=None, pattern="^(CUSTOMER|SUPPLIER|BOTH)$")
    locality: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    is_active: bool | None = None


class AliasAddRequest(BaseModel):
    """Add an alias to a party or product."""

    alias: str = Field(min_length=1, max_length=80)


class ProductPackView(BaseModel):
    """Pack size DTO."""

    pack_code: str
    size_base: int


class ProductPackUpsert(BaseModel):
    """Set or update a pack size."""

    size: str
    unit: str


class ProductView(BaseModel):
    """Public product DTO."""

    id: UUID
    name: str
    aliases: list[str]
    category: str | None
    dimension: str
    display_unit: str
    is_loose: bool
    reorder_level_base: int
    is_active: bool
    packs: list[ProductPackView]
    allowed_units: list[str]


class ProductCreate(BaseModel):
    """Create a product."""

    name: str = Field(min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=80)
    dimension: str = Field(pattern="^(MASS|VOLUME|COUNT)$")
    display_unit: str = Field(min_length=1, max_length=20)
    is_loose: bool = False
    reorder_level_base: int = 0
    aliases: list[str] = Field(default_factory=list)


class ProductUpdate(BaseModel):
    """Update a product."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = Field(default=None, max_length=80)
    is_loose: bool | None = None
    reorder_level_base: int | None = None
    is_active: bool | None = None


class UnitView(BaseModel):
    """Global unit definition view."""

    code: str
    dimension: str
    factor_to_base: int
    aliases: list[str]
