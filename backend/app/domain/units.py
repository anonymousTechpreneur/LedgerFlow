"""Standardised base units, trade units, and per-product pack definitions.

All stored quantities are integers in base units (g, ml, or piece).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from app.core.errors import DomainError


class Dimension(StrEnum):
    """Physical measurement dimension for a product."""

    MASS = "MASS"
    VOLUME = "VOLUME"
    COUNT = "COUNT"


@dataclass(frozen=True)
class UnitDef:
    """Definition of a standard global unit."""

    code: str
    dimension: Dimension
    factor_to_base: int
    aliases: tuple[str, ...]


GLOBAL_UNITS: Mapping[str, UnitDef] = {
    "g": UnitDef("g", Dimension.MASS, 1, ("g", "gm", "gms", "gram", "grams")),
    "kg": UnitDef(
        "kg", Dimension.MASS, 1_000, ("kg", "kgs", "kilo", "kilos", "kilogram", "kilograms")
    ),
    "quintal": UnitDef("quintal", Dimension.MASS, 100_000, ("quintal", "quintals", "qtl")),
    "tonne": UnitDef("tonne", Dimension.MASS, 1_000_000, ("tonne", "tonnes", "ton", "tons")),
    "ml": UnitDef("ml", Dimension.VOLUME, 1, ("ml", "millilitre", "milliliter", "millilitres")),
    "l": UnitDef(
        "l", Dimension.VOLUME, 1_000, ("l", "ltr", "ltrs", "litre", "litres", "liter", "liters")
    ),
    "piece": UnitDef("piece", Dimension.COUNT, 1, ("piece", "pieces", "pc", "pcs", "nag", "unit")),
    "dozen": UnitDef("dozen", Dimension.COUNT, 12, ("dozen", "dozens", "darjan", "doz")),
}


class PackCode(StrEnum):
    """Supported per-product pack codes."""

    BORI = "BORI"
    BAG = "BAG"
    KATTA = "KATTA"
    PETI = "PETI"
    TIN = "TIN"
    CARTON = "CARTON"
    PACKET = "PACKET"
    BOX = "BOX"
    TRAY = "TRAY"


PACK_ALIASES: Mapping[str, PackCode] = {
    "bori": PackCode.BORI,
    "bora": PackCode.BORI,
    "boriya": PackCode.BORI,
    "boriyan": PackCode.BORI,
    "bag": PackCode.BAG,
    "bags": PackCode.BAG,
    "thaila": PackCode.BAG,
    "thaili": PackCode.BAG,
    "katta": PackCode.KATTA,
    "katte": PackCode.KATTA,
    "peti": PackCode.PETI,
    "petiyan": PackCode.PETI,
    "tin": PackCode.TIN,
    "peepa": PackCode.TIN,
    "pipa": PackCode.TIN,
    "dabba": PackCode.TIN,
    "carton": PackCode.CARTON,
    "cartons": PackCode.CARTON,
    "packet": PackCode.PACKET,
    "packets": PackCode.PACKET,
    "pkt": PackCode.PACKET,
    "paket": PackCode.PACKET,
    "box": PackCode.BOX,
    "boxes": PackCode.BOX,
    "dibba": PackCode.BOX,
    "tray": PackCode.TRAY,
    "trays": PackCode.TRAY,
}

_UNIT_ALIAS_INDEX: dict[str, str] = {
    alias: code for code, udef in GLOBAL_UNITS.items() for alias in udef.aliases
}


@dataclass(frozen=True)
class PackDef:
    """Per-product pack size in base units."""

    code: PackCode
    size_base: int


@dataclass(frozen=True)
class ProductUnits:
    """Unit configuration for a single product."""

    dimension: Dimension
    display_unit: str
    packs: tuple[PackDef, ...] = ()


@dataclass(frozen=True)
class ResolvedUnit:
    """Result of resolving a unit or pack mention against a product."""

    code: str
    factor_to_base: int
    is_pack: bool


def canonical_unit(mention: str) -> str | None:
    """Map a raw unit or pack mention to its canonical code, or None if unknown."""
    key = mention.strip().lower()
    if not key:
        return None
    if key in _UNIT_ALIAS_INDEX:
        return _UNIT_ALIAS_INDEX[key]
    if key in PACK_ALIASES:
        return PACK_ALIASES[key].value
    upper = key.upper()
    if upper in PackCode.__members__:
        return upper
    return None


def resolve_unit(code_or_mention: str, product: ProductUnits) -> ResolvedUnit:
    """Resolve a unit or pack against a product's dimension and packs.

    Args:
        code_or_mention: Canonical code or spoken unit/pack word.
        product: Product unit specification.

    Returns:
        ResolvedUnit with base conversion factor.

    Raises:
        DomainError: With code UNIT_UNKNOWN, UNIT_INCOMPATIBLE, or PACK_SIZE_UNKNOWN.
    """
    canon = canonical_unit(code_or_mention)
    if canon is None:
        raise DomainError("UNIT_UNKNOWN", f"Unknown unit: {code_or_mention!r}")

    if canon in GLOBAL_UNITS:
        udef = GLOBAL_UNITS[canon]
        if udef.dimension != product.dimension:
            raise DomainError(
                "UNIT_INCOMPATIBLE",
                f"Unit '{canon}' ({udef.dimension}) is incompatible with {product.dimension}.",
            )
        return ResolvedUnit(code=udef.code, factor_to_base=udef.factor_to_base, is_pack=False)

    for pack in product.packs:
        if pack.code.value == canon:
            return ResolvedUnit(code=canon, factor_to_base=pack.size_base, is_pack=True)

    raise DomainError(
        "PACK_SIZE_UNKNOWN",
        f"Pack '{canon}' has no configured size for this product.",
        details={"pack_code": canon},
    )


def to_base(quantity: Decimal, unit: ResolvedUnit) -> int:
    """Convert a Decimal quantity in a resolved unit to integer base units.

    Raises:
        DomainError: With NON_INTEGRAL_QTY if quantity <= 0 or not an integer in base units.
    """
    if not quantity.is_finite() or quantity <= 0:
        raise DomainError("NON_INTEGRAL_QTY", "Quantity must be positive.")
    raw = quantity * Decimal(unit.factor_to_base)
    if raw != raw.to_integral_value():
        raise DomainError(
            "NON_INTEGRAL_QTY",
            f"Quantity {quantity} {unit.code} does not convert to whole base units.",
        )
    return int(raw)


def allowed_units(product: ProductUnits) -> list[str]:
    """Return all valid unit and pack codes for a product."""
    globals_for_dim = [
        code for code, udef in GLOBAL_UNITS.items() if udef.dimension == product.dimension
    ]
    pack_codes = [p.code.value for p in product.packs]
    return globals_for_dim + pack_codes


def format_quantity(qty_base: int, product: ProductUnits) -> str:
    """Format base-unit quantity with largest pack first, then display unit remainder.

    Example:
        With 30 kg bori and display_unit='kg', 374000 g -> '12 bori + 14 kg'.
    """
    sign = "-" if qty_base < 0 else ""
    rem = abs(qty_base)
    disp = GLOBAL_UNITS.get(product.display_unit)
    disp_factor = disp.factor_to_base if disp else 1
    disp_label = disp.code if disp else product.display_unit

    if rem == 0:
        return f"0 {disp_label}"

    parts: list[str] = []
    sorted_packs = sorted(product.packs, key=lambda p: p.size_base, reverse=True)
    if sorted_packs and rem >= sorted_packs[-1].size_base:
        largest = sorted_packs[0]
        if rem >= largest.size_base:
            count, rem = divmod(rem, largest.size_base)
            parts.append(f"{count} {largest.code.value.lower()}")

    if rem > 0:
        if rem % disp_factor == 0:
            parts.append(f"{rem // disp_factor} {disp_label}")
        else:
            val = (Decimal(rem) / Decimal(disp_factor)).normalize()
            parts.append(f"{val} {disp_label}")

    return f"{sign}{' + '.join(parts)}"
