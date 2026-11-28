"""Pure stock movement deltas and negative-stock warning rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from app.domain.draft import TxnKind
from app.domain.issues import Issue, IssueCode, Severity


@dataclass(frozen=True)
class StockDelta:
    """Signed base-unit stock change for a single product."""

    product_id: UUID
    qty_base_signed: int


def stock_deltas(kind: TxnKind, lines: list[tuple[UUID, int]]) -> list[StockDelta]:
    """Compute signed stock movements for SALE (-qty), PURCHASE (+qty), or ADJUSTMENT."""
    if kind == TxnKind.SALE:
        return [StockDelta(product_id=pid, qty_base_signed=-qty) for pid, qty in lines]
    if kind == TxnKind.PURCHASE:
        return [StockDelta(product_id=pid, qty_base_signed=qty) for pid, qty in lines]
    if kind == TxnKind.ADJUSTMENT:
        return [StockDelta(product_id=pid, qty_base_signed=qty) for pid, qty in lines]
    return []


def negative_stock_warnings(
    current: Mapping[UUID, int],
    deltas: list[StockDelta],
) -> list[Issue]:
    """Return NEGATIVE_STOCK warnings for any product whose resulting stock < 0."""
    projected: dict[UUID, int] = dict(current)
    for d in deltas:
        projected[d.product_id] = projected.get(d.product_id, 0) + d.qty_base_signed

    warnings: list[Issue] = []
    for pid, final_qty in projected.items():
        if final_qty < 0:
            warnings.append(
                Issue(
                    code=IssueCode.NEGATIVE_STOCK,
                    severity=Severity.WARNING,
                    path=f"stock.{pid}",
                    message="Stock will go negative.",
                    data={"product_id": str(pid), "projected_base": final_qty},
                )
            )
    return warnings
