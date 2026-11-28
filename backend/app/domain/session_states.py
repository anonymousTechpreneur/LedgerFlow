"""Pure draft session state machine."""

from __future__ import annotations

from enum import StrEnum

from app.core.errors import DomainError


class SessionStatus(StrEnum):
    """Lifecycle states for a draft session."""

    DRAFT = "DRAFT"
    PAUSED = "PAUSED"
    READY = "READY"
    COMMITTED = "COMMITTED"
    CANCELLED = "CANCELLED"


class SessionEvent(StrEnum):
    """Events that trigger session state transitions."""

    OP_APPLIED = "OP_APPLIED"
    PAUSE = "PAUSE"
    RESUME = "RESUME"
    CONFIRM = "CONFIRM"
    CANCEL = "CANCEL"


_TRANSITIONS: dict[tuple[SessionStatus, SessionEvent], SessionStatus | None] = {
    (SessionStatus.DRAFT, SessionEvent.PAUSE): SessionStatus.PAUSED,
    (SessionStatus.READY, SessionEvent.PAUSE): SessionStatus.PAUSED,
    (SessionStatus.PAUSED, SessionEvent.PAUSE): SessionStatus.PAUSED,
}


def next_status(current: SessionStatus, event: SessionEvent, ready: bool) -> SessionStatus:
    """Compute the next SessionStatus or raise DomainError(INVALID_TRANSITION)."""
    if current in (SessionStatus.COMMITTED, SessionStatus.CANCELLED):
        raise DomainError("INVALID_TRANSITION", f"Session is already {current.value}.")
    if event == SessionEvent.CANCEL:
        return SessionStatus.CANCELLED
    if (current, event) in _TRANSITIONS:
        res = _TRANSITIONS[(current, event)]
        if res is not None:
            return res
    if event == SessionEvent.OP_APPLIED and current in (SessionStatus.DRAFT, SessionStatus.READY):
        return SessionStatus.READY if ready else SessionStatus.DRAFT
    if event == SessionEvent.RESUME and current != SessionStatus.COMMITTED:
        return SessionStatus.READY if ready else SessionStatus.DRAFT
    if event == SessionEvent.CONFIRM and current == SessionStatus.READY and ready:
        return SessionStatus.COMMITTED
    raise DomainError("INVALID_TRANSITION", f"Invalid transition {current.value} -> {event.value}.")
