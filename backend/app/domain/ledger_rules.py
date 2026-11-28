"""Pure ledger posting and reversal rules."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.domain.draft import PaymentMode, PaymentPart, TxnKind


class EntryType(StrEnum):
    """Ledger entry classification."""

    BILL = "BILL"
    SETTLEMENT = "SETTLEMENT"
    RECEIPT = "RECEIPT"
    PAYMENT = "PAYMENT"
    OPENING = "OPENING"
    REVERSAL = "REVERSAL"


@dataclass(frozen=True)
class Posting:
    """Single signed ledger posting (+ = party owes us, - = we owe party)."""

    entry_type: EntryType
    amount_signed: int


def ledger_postings(
    kind: TxnKind,
    total_paise: int,
    payments: list[PaymentPart],
) -> list[Posting]:
    """Compute signed ledger postings for a confirmed transaction."""
    paid_now = sum(
        p.amount_paise or 0 for p in payments if p.mode in (PaymentMode.CASH, PaymentMode.DIGITAL)
    )
    if kind == TxnKind.SALE:
        postings = [Posting(entry_type=EntryType.BILL, amount_signed=total_paise)]
        if paid_now > 0:
            postings.append(Posting(entry_type=EntryType.SETTLEMENT, amount_signed=-paid_now))
        return postings

    if kind == TxnKind.PURCHASE:
        postings = [Posting(entry_type=EntryType.BILL, amount_signed=-total_paise)]
        if paid_now > 0:
            postings.append(Posting(entry_type=EntryType.SETTLEMENT, amount_signed=paid_now))
        return postings

    if kind == TxnKind.RECEIPT:
        return [Posting(entry_type=EntryType.RECEIPT, amount_signed=-abs(total_paise))]

    if kind == TxnKind.PAYMENT:
        return [Posting(entry_type=EntryType.PAYMENT, amount_signed=abs(total_paise))]

    if kind == TxnKind.OPENING:
        return [Posting(entry_type=EntryType.OPENING, amount_signed=total_paise)]

    return []


def reversal_postings(original: list[Posting]) -> list[Posting]:
    """Negate every posting from the original transaction as REVERSAL entries."""
    return [
        Posting(entry_type=EntryType.REVERSAL, amount_signed=-p.amount_signed) for p in original
    ]
