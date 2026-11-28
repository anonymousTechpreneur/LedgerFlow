from uuid import UUID

from app.domain.clarifications import ClarificationKind, from_issue
from app.domain.draft import (
    Draft,
    DraftLine,
    EntitySlot,
    MatchState,
    PaymentMode,
    PaymentPart,
    TxnKind,
)
from app.domain.issues import IssueCode, Severity
from app.domain.units import Dimension, PackCode, PackDef, ProductUnits
from app.domain.validation import ProductInfo, ValidationContext, evaluate


def _ctx(stock: int = 100_000, ack: frozenset[str] = frozenset()) -> ValidationContext:
    pid = UUID(int=10)
    return ValidationContext(
        products={
            pid: ProductInfo(
                id=pid,
                name="Chana Dal",
                units=ProductUnits(
                    dimension=Dimension.MASS,
                    display_unit="kg",
                    packs=(PackDef(PackCode.BORI, 30_000),),
                ),
            )
        },
        party_exists=lambda u: u == UUID(int=20),
        stock_base={pid: stock},
        acknowledged=ack,
    )


def test_validation_ready_and_partial_payments() -> None:
    draft = Draft(
        kind=TxnKind.SALE,
        firm_id=UUID(int=1),
        party=EntitySlot(id=UUID(int=20), mention="Ram", state=MatchState.VERIFIED),
        lines=[
            DraftLine(
                line_id="L1",
                product=EntitySlot(id=UUID(int=10), mention="Chana Dal", state=MatchState.VERIFIED),
                quantity="50",
                unit="kg",
                rate_paise=8200,
            )
        ],
        payments=[
            PaymentPart(mode=PaymentMode.CASH, amount_paise=200_000),
            PaymentPart(mode=PaymentMode.UDHAAR, amount_paise=None),
        ],
    )
    ev = evaluate(draft, _ctx())
    assert ev.ready is True
    assert ev.computed.total_paise == 410_000
    assert ev.computed.payments[1].amount_paise == 210_000


def test_validation_payment_errors_and_negative_stock() -> None:
    draft = Draft(
        kind=TxnKind.SALE,
        firm_id=UUID(int=1),
        party=EntitySlot(id=UUID(int=20), mention="Ram", state=MatchState.VERIFIED),
        lines=[
            DraftLine(
                line_id="L1",
                product=EntitySlot(id=UUID(int=10), mention="Chana Dal", state=MatchState.VERIFIED),
                quantity="50",
                unit="kg",
                rate_paise=8200,
            )
        ],
        payments=[PaymentPart(mode=PaymentMode.CASH, amount_paise=100_000)],
    )
    ev = evaluate(draft, _ctx(stock=10_000))
    codes = {iss.code for iss in ev.issues}
    assert IssueCode.PAYMENT_SHORT in codes
    assert IssueCode.NEGATIVE_STOCK in codes
    neg = [iss for iss in ev.issues if iss.code == IssueCode.NEGATIVE_STOCK][0]
    assert neg.severity == Severity.WARNING

    clar = from_issue(ev.blocking[0], draft, str)
    assert clar.kind == ClarificationKind.CHOOSE_ONE
