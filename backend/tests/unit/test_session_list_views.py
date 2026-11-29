from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.modules.sessions.schemas import SessionView, SlotView
from app.modules.sessions.service import SessionService


def test_list_open_sessions_returns_complete_views(monkeypatch: pytest.MonkeyPatch) -> None:
    business_id = uuid4()
    firm_id = uuid4()
    row = object()
    view = SessionView(
        id=uuid4(),
        firm_id=firm_id,
        kind="SALE",
        status="DRAFT",
        version=1,
        party=SlotView(id=None, label=None, state=None),
        lines=[],
        payments=[],
        amount_paise=None,
        note=None,
        total_paise=0,
        issues=[],
        warnings=[],
        ready=False,
        open_clarification=None,
        committed_txn_id=None,
        updated_at=datetime.now(UTC),
    )
    service = SessionService(
        db=Mock(),
        settings=Mock(),
        clock=Mock(),
        catalogue=Mock(),
    )
    list_rows = Mock(return_value=[row])
    make_view = Mock(return_value=view)
    monkeypatch.setattr(service._repo, "list_open_sessions", list_rows)
    monkeypatch.setattr(service, "_to_view", make_view)

    assert service.list_open_sessions(business_id, firm_id) == [view]
    list_rows.assert_called_once_with(business_id, firm_id)
    make_view.assert_called_once_with(business_id, row)
