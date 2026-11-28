from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.errors import DomainError
from app.domain.money import format_inr, line_amount, parse_rupees


def test_parse_rupees_valid() -> None:
    assert parse_rupees("82") == 8200
    assert parse_rupees("82.5") == 8250
    assert parse_rupees(Decimal("12.34")) == 1234


def test_parse_rupees_invalid() -> None:
    with pytest.raises(DomainError):
        parse_rupees("-1")
    with pytest.raises(DomainError):
        parse_rupees("1.234")
    with pytest.raises(DomainError):
        parse_rupees("abc")


def test_format_inr_indian_grouping() -> None:
    assert format_inr(1234567) == "₹12,345.67"
    assert format_inr(0) == "₹0.00"
    assert format_inr(-10000) == "-₹100.00"
    assert format_inr(1686000) == "₹16,860.00"


@given(
    rate=st.integers(min_value=1, max_value=1_000_000),
    factor=st.sampled_from([1, 12, 1000, 30_000, 100_000]),
    qty=st.integers(min_value=1, max_value=1_000_000),
)
def test_line_amount_rounding_within_half_paise(rate: int, factor: int, qty: int) -> None:
    amt = line_amount(rate, factor, qty)
    exact = (Decimal(rate) * Decimal(qty)) / Decimal(factor)
    assert abs(Decimal(amt) - exact) <= Decimal("0.5")
