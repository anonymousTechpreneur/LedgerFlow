from uuid import UUID

from hypothesis import given
from hypothesis import strategies as st

from app.domain.draft import PaymentMode, PaymentPart, TxnKind
from app.domain.ledger_rules import EntryType, ledger_postings, reversal_postings
from app.domain.stock_rules import negative_stock_warnings, stock_deltas


@given(
    total=st.integers(min_value=100, max_value=10_000_000),
    cash=st.integers(min_value=0, max_value=10_000_000),
)
def test_reversal_postings_sum_to_zero(total: int, cash: int) -> None:
    paid = min(total, cash)
    parts = [
        PaymentPart(mode=PaymentMode.CASH, amount_paise=paid),
        PaymentPart(mode=PaymentMode.UDHAAR, amount_paise=total - paid),
    ]
    orig = ledger_postings(TxnKind.SALE, total, parts)
    rev = reversal_postings(orig)
    assert all(p.entry_type == EntryType.REVERSAL for p in rev)
    assert sum(p.amount_signed for p in orig) + sum(p.amount_signed for p in rev) == 0


def test_stock_deltas_and_negative_warning() -> None:
    pid = UUID(int=10)
    deltas = stock_deltas(TxnKind.SALE, [(pid, 50_000)])
    assert deltas[0].qty_base_signed == -50_000
    warnings = negative_stock_warnings({pid: 20_000}, deltas)
    assert len(warnings) == 1
