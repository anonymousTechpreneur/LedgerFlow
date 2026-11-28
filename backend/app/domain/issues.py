"""Validation issue codes, severities, and clarification priority order."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Severity(StrEnum):
    """Issue severity determining whether commit is blocked or requires acknowledgement."""

    BLOCKING = "BLOCKING"
    WARNING = "WARNING"


class IssueCode(StrEnum):
    """Canonical deterministic validation issue codes."""

    PARTY_MISSING = "PARTY_MISSING"
    PARTY_AMBIGUOUS = "PARTY_AMBIGUOUS"
    PARTY_UNKNOWN = "PARTY_UNKNOWN"
    PARTY_MATCH_UNVERIFIED = "PARTY_MATCH_UNVERIFIED"
    PRODUCT_AMBIGUOUS = "PRODUCT_AMBIGUOUS"
    PRODUCT_UNKNOWN = "PRODUCT_UNKNOWN"
    PRODUCT_MATCH_UNVERIFIED = "PRODUCT_MATCH_UNVERIFIED"
    QTY_MISSING = "QTY_MISSING"
    NON_INTEGRAL_QTY = "NON_INTEGRAL_QTY"
    UNIT_MISSING = "UNIT_MISSING"
    UNIT_UNKNOWN = "UNIT_UNKNOWN"
    UNIT_INCOMPATIBLE = "UNIT_INCOMPATIBLE"
    PACK_SIZE_UNKNOWN = "PACK_SIZE_UNKNOWN"
    RATE_MISSING = "RATE_MISSING"
    RATE_UNIT_INCOMPATIBLE = "RATE_UNIT_INCOMPATIBLE"
    UNGROUNDED_VALUE = "UNGROUNDED_VALUE"
    PAYMENT_MISSING = "PAYMENT_MISSING"
    PAYMENT_SHORT = "PAYMENT_SHORT"
    PAYMENT_EXCEEDS_TOTAL = "PAYMENT_EXCEEDS_TOTAL"
    MULTIPLE_REMAINDERS = "MULTIPLE_REMAINDERS"
    UDHAAR_NOT_ALLOWED = "UDHAAR_NOT_ALLOWED"
    AMOUNT_MISSING = "AMOUNT_MISSING"
    EMPTY_DRAFT = "EMPTY_DRAFT"
    NEGATIVE_STOCK = "NEGATIVE_STOCK"


class Issue(BaseModel):
    """Validation issue attached to a draft or line."""

    code: IssueCode
    severity: Severity
    path: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


ISSUE_PRIORITY: list[IssueCode] = [
    IssueCode.PARTY_MISSING,
    IssueCode.PARTY_AMBIGUOUS,
    IssueCode.PARTY_UNKNOWN,
    IssueCode.PARTY_MATCH_UNVERIFIED,
    IssueCode.EMPTY_DRAFT,
    IssueCode.PRODUCT_AMBIGUOUS,
    IssueCode.PRODUCT_UNKNOWN,
    IssueCode.PRODUCT_MATCH_UNVERIFIED,
    IssueCode.UNGROUNDED_VALUE,
    IssueCode.QTY_MISSING,
    IssueCode.UNIT_MISSING,
    IssueCode.UNIT_UNKNOWN,
    IssueCode.UNIT_INCOMPATIBLE,
    IssueCode.PACK_SIZE_UNKNOWN,
    IssueCode.NON_INTEGRAL_QTY,
    IssueCode.RATE_MISSING,
    IssueCode.RATE_UNIT_INCOMPATIBLE,
    IssueCode.AMOUNT_MISSING,
    IssueCode.PAYMENT_MISSING,
    IssueCode.UDHAAR_NOT_ALLOWED,
    IssueCode.MULTIPLE_REMAINDERS,
    IssueCode.PAYMENT_EXCEEDS_TOTAL,
    IssueCode.PAYMENT_SHORT,
    IssueCode.NEGATIVE_STOCK,
]
