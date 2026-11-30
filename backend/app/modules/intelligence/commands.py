"""Deterministic command models emitted by the translator and executed by the pipeline."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.clarifications import Clarification
from app.domain.draft import DraftOp, TxnKind


class NewSessionCmd(BaseModel):
    """Create a new draft session (optionally pausing the active one)."""

    firm_id: UUID
    kind: TxnKind
    ops: list[DraftOp] = Field(default_factory=list)
    pause_session_id: UUID | None = None


class ApplyOpsCmd(BaseModel):
    """Apply ops to an existing session."""

    session_id: UUID
    expected_version: int
    ops: list[DraftOp]


class PauseSessionCmd(BaseModel):
    """Pause a session."""

    session_id: UUID


class ResumeSessionCmd(BaseModel):
    """Resume a paused session."""

    session_id: UUID


class CancelSessionCmd(BaseModel):
    """Cancel a session."""

    session_id: UUID


class ConfirmSessionCmd(BaseModel):
    """Confirm and commit a session."""

    session_id: UUID
    expected_version: int


class AskClarificationCmd(BaseModel):
    """Persist and surface a clarification."""

    clarification: Clarification
    session_id: UUID | None = None


class NavigateCmd(BaseModel):
    """Return a known navigation destination without changing ledger data."""

    destination: Literal["HOME", "BALANCES", "INVENTORY", "HISTORY", "REPORTS", "SETTINGS"]
    party_id: UUID | None = None
    product_id: UUID | None = None


class RunQueryCmd(BaseModel):
    """Execute a deterministic query template."""

    template: str
    params: dict[str, Any] = Field(default_factory=dict)


class RunFreeformQueryCmd(BaseModel):
    """Execute a freeform question via the guarded SQL Agent."""

    question: str


class IgnoreCmd(BaseModel):
    """No-op for speech not addressed to the system."""

    reason: str


class UnclearCmd(BaseModel):
    """Surface NOT_UNDERSTOOD message."""

    message: str


Command = (
    NewSessionCmd
    | ApplyOpsCmd
    | PauseSessionCmd
    | ResumeSessionCmd
    | CancelSessionCmd
    | ConfirmSessionCmd
    | AskClarificationCmd
    | NavigateCmd
    | RunQueryCmd
    | RunFreeformQueryCmd
    | IgnoreCmd
    | UnclearCmd
)
