"""Exact integer paise arithmetic and Indian currency formatting.

Must never use floats for money. Inputs use Decimal or numeric strings.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.core.errors import DomainError

Paise = int


def parse_rupees(value: Decimal | str) -> Paise:
    """Convert a rupee Decimal or string to integer paise.

    Args:
        value: Rupee amount (e.g., '82', '82.5', Decimal('12.34')).

    Returns:
        Non-negative integer paise.

    Raises:
        DomainError: If value is negative, non-numeric, or has more than 2 decimals.

    Example:
        >>> parse_rupees("82.5")
        8250
    """
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DomainError("INVALID_AMOUNT", f"Invalid rupee amount: {value!r}") from exc

    if not dec.is_finite() or dec < 0:
        raise DomainError("INVALID_AMOUNT", f"Amount must be non-negative: {value!r}")

    scaled = dec * Decimal(100)
    if scaled != scaled.to_integral_value():
        raise DomainError("INVALID_AMOUNT", f"More than 2 decimal places: {value!r}")

    return int(scaled)


def line_amount(rate_paise: Paise, rate_unit_factor: int, qty_base: int) -> Paise:
    """Compute exact line amount rounded half-up to the nearest paise.

    Args:
        rate_paise: Rate in paise per rate unit.
        rate_unit_factor: Base-unit factor of the rate unit (e.g. 1000 for kg).
        qty_base: Quantity in base units (e.g. grams).

    Returns:
        Integer paise rounded half-up.

    Raises:
        DomainError: If rate_unit_factor <= 0 or inputs are negative.
    """
    if rate_unit_factor <= 0:
        raise DomainError("INVALID_UNIT", "Rate unit factor must be positive.")
    if rate_paise < 0 or qty_base < 0:
        raise DomainError("INVALID_AMOUNT", "Rate and quantity must be non-negative.")

    raw = (Decimal(rate_paise) * Decimal(qty_base)) / Decimal(rate_unit_factor)
    return int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_inr(paise: Paise) -> str:
    """Format integer paise using Indian digit grouping and ₹ symbol.

    Args:
        paise: Signed integer paise.

    Returns:
        Formatted string such as '₹12,345.67' or '-₹100.00'.
    """
    sign = "-" if paise < 0 else ""
    abs_p = abs(paise)
    rupees, rem = divmod(abs_p, 100)
    s = str(rupees)
    if len(s) <= 3:
        grouped = s
    else:
        last3 = s[-3:]
        rest = s[:-3]
        parts: list[str] = []
        while len(rest) > 2:
            parts.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.append(rest)
        grouped = ",".join(reversed(parts)) + "," + last3
    return f"{sign}₹{grouped}.{rem:02d}"
