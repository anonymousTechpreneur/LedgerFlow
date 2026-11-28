from uuid import UUID

import pytest

from app.core.errors import DomainError
from app.domain.draft import (
    AddLine,
    Draft,
    EntitySlot,
    MatchState,
    PaymentMode,
    PaymentPart,
    RemoveLine,
    SetParty,
    SetPayments,
    TxnKind,
    UpdateLine,
    apply_op,
    resolve_line_ref,
)
from app.domain.session_states import SessionEvent, SessionStatus, next_status


def test_apply_ops_and_resolve_line_ref() -> None:
    firm_id = UUID(int=1)
    p1 = UUID(int=10)
    p2 = UUID(int=11)
    draft = Draft(kind=TxnKind.SALE, firm_id=firm_id)
    draft = apply_op(
        draft, SetParty(party=EntitySlot(id=UUID(int=20), mention="Ram", state=MatchState.VERIFIED))
    )
    draft = apply_op(
        draft,
        AddLine(
            product=EntitySlot(id=p1, mention="Chana Dal", state=MatchState.VERIFIED),
            quantity="50",
            unit="kg",
            rate_paise=8200,
        ),
    )
    draft = apply_op(
        draft,
        AddLine(
            product=EntitySlot(id=p2, mention="Sugar", state=MatchState.VERIFIED),
            quantity="10",
            unit="kg",
            rate_paise=4400,
        ),
    )
    assert resolve_line_ref(draft, "LAST") == "L2"
    assert resolve_line_ref(draft, "L1") == "L1"
    assert resolve_line_ref(draft, "chana dal") == "L1"

    draft = apply_op(draft, UpdateLine(line_id="L1", quantity="55"))
    assert draft.lines[0].quantity == "55"

    draft = apply_op(draft, RemoveLine(line_id="L2"))
    assert len(draft.lines) == 1

    draft = apply_op(draft, SetPayments(parts=[PaymentPart(mode=PaymentMode.UDHAAR)]))
    assert draft.payments[0].mode == PaymentMode.UDHAAR


def test_session_state_transitions() -> None:
    assert (
        next_status(SessionStatus.DRAFT, SessionEvent.OP_APPLIED, ready=True) == SessionStatus.READY
    )
    assert next_status(SessionStatus.READY, SessionEvent.PAUSE, ready=True) == SessionStatus.PAUSED
    assert next_status(SessionStatus.PAUSED, SessionEvent.RESUME, ready=True) == SessionStatus.READY
    assert (
        next_status(SessionStatus.READY, SessionEvent.CONFIRM, ready=True)
        == SessionStatus.COMMITTED
    )

    with pytest.raises(DomainError):
        next_status(SessionStatus.DRAFT, SessionEvent.CONFIRM, ready=False)
    with pytest.raises(DomainError):
        next_status(SessionStatus.COMMITTED, SessionEvent.PAUSE, ready=True)
