from decimal import Decimal

import pytest

from app.core.errors import DomainError
from app.domain.units import (
    GLOBAL_UNITS,
    PACK_ALIASES,
    Dimension,
    PackCode,
    PackDef,
    ProductUnits,
    canonical_unit,
    format_quantity,
    resolve_unit,
    to_base,
)


def test_all_global_units_and_pack_aliases_resolve() -> None:
    for code, udef in GLOBAL_UNITS.items():
        assert canonical_unit(code) == code
        for alias in udef.aliases:
            assert canonical_unit(alias) == code

    for alias, pcode in PACK_ALIASES.items():
        assert canonical_unit(alias) == pcode.value


def test_resolve_unit_and_packs() -> None:
    chana = ProductUnits(
        dimension=Dimension.MASS,
        display_unit="kg",
        packs=(PackDef(PackCode.BORI, 30_000),),
    )
    res_kg = resolve_unit("kilo", chana)
    assert res_kg.code == "kg"
    assert res_kg.factor_to_base == 1_000
    assert to_base(Decimal("50"), res_kg) == 50_000

    res_bori = resolve_unit("bori", chana)
    assert res_bori.is_pack is True
    assert to_base(Decimal("2"), res_bori) == 60_000

    with pytest.raises(DomainError) as exc_info:
        resolve_unit("litre", chana)
    assert exc_info.value.code == "UNIT_INCOMPATIBLE"

    with pytest.raises(DomainError) as exc_info:
        resolve_unit("peti", chana)
    assert exc_info.value.code == "PACK_SIZE_UNKNOWN"

    with pytest.raises(DomainError) as exc_info:
        to_base(Decimal("0.3333"), res_kg)
    assert exc_info.value.code == "NON_INTEGRAL_QTY"


def test_format_quantity_pack_and_remainder() -> None:
    chana = ProductUnits(
        dimension=Dimension.MASS,
        display_unit="kg",
        packs=(PackDef(PackCode.BORI, 30_000),),
    )
    assert format_quantity(374_000, chana) == "12 bori + 14 kg"
    assert format_quantity(0, chana) == "0 kg"
    assert format_quantity(-20_000, chana) == "-20 kg"
