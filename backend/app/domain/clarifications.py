"""Clarification models and deterministic Issue -> Clarification mapping."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.draft import Draft
from app.domain.issues import Issue, IssueCode
from app.domain.money import format_inr


class ClarificationKind(StrEnum):
    """Types of owner clarifications."""

    CHOOSE_ONE = "CHOOSE_ONE"
    PROVIDE_VALUE = "PROVIDE_VALUE"
    CONFIRM_MATCH = "CONFIRM_MATCH"
    CONFIRM_ACTION = "CONFIRM_ACTION"


class ValueType(StrEnum):
    """Expected value type for PROVIDE_VALUE clarifications."""

    QUANTITY = "QUANTITY"
    RATE = "RATE"
    AMOUNT = "AMOUNT"
    PACK_SIZE = "PACK_SIZE"
    TEXT = "TEXT"


class Option(BaseModel):
    """Selectable option in a clarification card."""

    key: str
    label: str
    value: str | None = None


class Clarification(BaseModel):
    """Suspended deterministic command waiting for owner input."""

    kind: ClarificationKind
    question: str
    options: list[Option] = Field(default_factory=list)
    expects: ValueType | None = None
    resume: dict[str, Any]


def _extract_line_id(path: str) -> str | None:
    parts = path.split(".")
    if len(parts) >= 2 and parts[0] == "lines":
        return parts[1]
    return None


def from_issue(
    issue: Issue,
    draft: Draft,
    labels: Callable[[UUID], str],
    session_id: UUID | None = None,
) -> Clarification:
    """Convert the highest-priority blocking Issue into a Clarification."""
    sid = str(session_id) if session_id else None
    line_id = _extract_line_id(issue.path)
    base_resume = {
        "type": "FILL_ISSUE",
        "session_id": sid,
        "issue_code": issue.code.value,
        "path": issue.path,
    }

    if issue.code in (IssueCode.PARTY_AMBIGUOUS, IssueCode.PRODUCT_AMBIGUOUS):
        raw_opts = issue.data.get("options", [])
        options = [
            Option(key=str(idx + 1), label=labels(UUID(oid)), value=oid)
            for idx, oid in enumerate(raw_opts)
        ]
        mention = issue.data.get("mention") or ""
        if issue.code == IssueCode.PARTY_AMBIGUOUS:
            options.append(Option(key="new", label=f'Create new customer "{mention}"', value="new"))
            q = f"Which {mention}?" if mention else "Which party?"
        else:
            q = f"Which {mention}?" if mention else "Which product?"
        return Clarification(
            kind=ClarificationKind.CHOOSE_ONE, question=q, options=options, resume=base_resume
        )

    if issue.code in (IssueCode.PARTY_MATCH_UNVERIFIED, IssueCode.PRODUCT_MATCH_UNVERIFIED):
        target_id = issue.data.get("party_id") or issue.data.get("product_id")
        target_label = labels(UUID(target_id)) if target_id else ""
        mention = issue.data.get("mention") or ""
        return Clarification(
            kind=ClarificationKind.CONFIRM_MATCH,
            question=f'Did you mean "{target_label}" for "{mention}"?',
            options=[
                Option(key="yes", label=f"Yes, {target_label}", value=target_id),
                Option(key="no", label="No, choose another", value="no"),
            ],
            resume={**base_resume, "type": "CONFIRM_MATCH", "target_id": target_id},
        )

    if issue.code == IssueCode.PACK_SIZE_UNKNOWN:
        pack_code = issue.data.get("pack_code", "pack")
        return Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question=f"How many kg/units in 1 {pack_code}?",
            expects=ValueType.PACK_SIZE,
            resume={**base_resume, "line_id": line_id, "pack_code": pack_code},
        )

    if issue.code in (IssueCode.RATE_MISSING, IssueCode.UNGROUNDED_VALUE) and "rate" in issue.path:
        return Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="What is the rate per unit (in ₹)?",
            expects=ValueType.RATE,
            resume={**base_resume, "line_id": line_id},
        )

    if issue.code in (
        IssueCode.QTY_MISSING,
        IssueCode.UNIT_MISSING,
        IssueCode.NON_INTEGRAL_QTY,
        IssueCode.UNGROUNDED_VALUE,
    ):
        return Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="What is the quantity and unit?",
            expects=ValueType.QUANTITY,
            resume={**base_resume, "line_id": line_id},
        )

    if issue.code == IssueCode.AMOUNT_MISSING:
        return Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="What is the amount (in ₹)?",
            expects=ValueType.AMOUNT,
            resume=base_resume,
        )

    if issue.code in (IssueCode.PAYMENT_MISSING, IssueCode.PAYMENT_SHORT):
        shortfall = issue.data.get("shortfall_paise")
        q = (
            f"How to settle remaining {format_inr(int(shortfall))}?"
            if shortfall is not None
            else "How was this paid?"
        )
        opts = [
            Option(key="CASH", label="Cash", value="CASH"),
            Option(key="DIGITAL", label="Digital / UPI", value="DIGITAL"),
        ]
        if draft.party.id is not None:
            opts.append(Option(key="UDHAAR", label="Udhaar (Credit)", value="UDHAAR"))
        return Clarification(
            kind=ClarificationKind.CHOOSE_ONE,
            question=q,
            options=opts,
            resume=base_resume,
        )

    return Clarification(
        kind=ClarificationKind.PROVIDE_VALUE,
        question=issue.message,
        expects=ValueType.TEXT,
        resume=base_resume,
    )
