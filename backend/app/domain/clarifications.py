"""Clarification models and deterministic Issue -> Clarification mapping."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.draft import Draft, TxnKind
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
        "line_id": line_id,
    }

    if issue.code in (IssueCode.PARTY_AMBIGUOUS, IssueCode.PRODUCT_AMBIGUOUS):
        raw_opts = issue.data.get("options", [])
        options = [
            Option(key=str(idx + 1), label=labels(UUID(oid)), value=oid)
            for idx, oid in enumerate(raw_opts)
        ]
        mention = issue.data.get("mention") or ""
        if issue.code == IssueCode.PARTY_AMBIGUOUS:
            q = f"Which {mention}?" if mention else "Which party?"
            options.append(Option(key="new", label="Create a new party", value="new"))
        else:
            q = f"Which {mention}?" if mention else "Which product?"
            options.append(Option(key="new", label="Create a new product", value="new"))
        return Clarification(
            kind=ClarificationKind.CHOOSE_ONE, question=q, options=options, resume=base_resume
        )

    if issue.code in (IssueCode.PARTY_MATCH_UNVERIFIED, IssueCode.PRODUCT_MATCH_UNVERIFIED):
        target_id = issue.data.get("party_id") or issue.data.get("product_id")
        target_label = labels(UUID(target_id)) if target_id else ""
        mention = issue.data.get("mention") or ""
        options = [
            Option(key="yes", label=f"Yes, {target_label}", value=target_id),
            Option(key="no", label="No, choose another", value="no"),
        ]
        if issue.code == IssueCode.PARTY_MATCH_UNVERIFIED:
            options.append(Option(key="new", label="Create a new party", value="new"))
        else:
            options.append(Option(key="new", label="Create a new product", value="new"))
        return Clarification(
            kind=ClarificationKind.CONFIRM_MATCH,
            question=f'Did you mean "{target_label}" for "{mention}"?',
            options=options,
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

    if issue.code in (IssueCode.UNIT_MISSING, IssueCode.UNIT_UNKNOWN, IssueCode.UNIT_INCOMPATIBLE):
        return Clarification(
            kind=ClarificationKind.PROVIDE_VALUE,
            question="What is the unit?",
            expects=ValueType.TEXT,
            resume=base_resume,
        )

    if issue.code in (
        IssueCode.QTY_MISSING,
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

    if issue.code in (
        IssueCode.PAYMENT_MISSING, IssueCode.PAYMENT_SHORT, IssueCode.PAYMENT_EXCEEDS_TOTAL,
    ):
        shortfall = issue.data.get("shortfall_paise")
        q = (
            f"Payment exceeds the total by {format_inr(int(issue.data['excess_paise']))}. "
            "Edit the order, or replace all payments with:"
            if issue.code == IssueCode.PAYMENT_EXCEEDS_TOTAL else
            f"How to settle remaining {format_inr(int(shortfall))}?"
            if shortfall is not None
            else "How was this paid?"
        )
        replacing = issue.code == IssueCode.PAYMENT_EXCEEDS_TOTAL
        opts = [
            Option(key="CASH", label="Full total in cash" if replacing else "Cash", value="CASH"),
            Option(
                key="DIGITAL", label="Full total by digital / UPI" if replacing else "Digital / UPI",
                value="DIGITAL",
            ),
        ]
        if draft.party.id is not None and draft.kind in (TxnKind.SALE, TxnKind.PURCHASE):
            opts.append(Option(
                key="UDHAAR",
                label="Full total as udhaar (credit)" if replacing else "Udhaar (Credit)",
                value="UDHAAR",
            ))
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
