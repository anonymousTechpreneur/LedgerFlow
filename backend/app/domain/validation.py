"""Pure deterministic draft evaluation and computation engine."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.errors import DomainError
from app.domain.draft import Draft, DraftLine, MatchState, PaymentMode, PaymentPart, TxnKind
from app.domain.issues import ISSUE_PRIORITY, Issue, IssueCode, Severity
from app.domain.money import line_amount
from app.domain.units import ProductUnits, format_quantity, resolve_unit, to_base


@dataclass(frozen=True)
class ProductInfo:
    """Product metadata required for validation."""

    id: UUID
    name: str
    units: ProductUnits


@dataclass(frozen=True)
class ValidationContext:
    """In-memory snapshot needed to validate a draft deterministically."""

    products: Mapping[UUID, ProductInfo]
    party_exists: Callable[[UUID], bool]
    stock_base: Mapping[UUID, int]
    acknowledged: frozenset[str] = frozenset()
    allow_negative_with_ack: bool = True


class ComputedLine(BaseModel):
    """Computed base quantity, amount, and display string for a draft line."""

    line_id: str
    qty_base: int | None = None
    amount_paise: int | None = None
    qty_display: str | None = None


class ComputedDraft(BaseModel):
    """Computed totals and resolved payment splits for a draft."""

    lines: list[ComputedLine] = Field(default_factory=list)
    total_paise: int | None = None
    payments: list[PaymentPart] = Field(default_factory=list)


class Evaluation(BaseModel):
    """Full validation result: computed values plus ordered issues."""

    computed: ComputedDraft
    issues: list[Issue] = Field(default_factory=list)

    @property
    def blocking(self) -> list[Issue]:
        """Return only blocking issues."""
        return [item for item in self.issues if item.severity == Severity.BLOCKING]

    @property
    def ready(self) -> bool:
        """True when there are no blocking issues."""
        return len(self.blocking) == 0


def _validate_party(draft: Draft, ctx: ValidationContext, issues: list[Issue]) -> None:
    party = draft.party
    if party.id is None:
        if party.options:
            issues.append(
                Issue(
                    code=IssueCode.PARTY_AMBIGUOUS,
                    severity=Severity.BLOCKING,
                    path="party",
                    message="Multiple matching parties found.",
                    data={"options": [str(o) for o in party.options], "mention": party.mention},
                )
            )
        elif party.mention:
            issues.append(
                Issue(
                    code=IssueCode.PARTY_UNKNOWN,
                    severity=Severity.BLOCKING,
                    path="party",
                    message=f"Unknown party: {party.mention}",
                    data={"mention": party.mention},
                )
            )
        else:
            issues.append(
                Issue(
                    code=IssueCode.PARTY_MISSING,
                    severity=Severity.BLOCKING,
                    path="party",
                    message="Party is required.",
                )
            )
        return

    if not ctx.party_exists(party.id):
        issues.append(
            Issue(
                code=IssueCode.PARTY_UNKNOWN,
                severity=Severity.BLOCKING,
                path="party",
                message="Selected party does not exist.",
            )
        )
        return

    if party.state == MatchState.LLM_UNVERIFIED:
        issues.append(
            Issue(
                code=IssueCode.PARTY_MATCH_UNVERIFIED,
                severity=Severity.BLOCKING,
                path="party",
                message=f"Confirm party match for '{party.mention}'.",
                data={"party_id": str(party.id), "mention": party.mention},
            )
        )


def _evaluate_line(line: DraftLine, ctx: ValidationContext, issues: list[Issue]) -> ComputedLine:
    """Validate a single line and compute its base quantity and paise amount."""
    pinfo = _validate_line_product(line, ctx, issues)
    qty_base, qty_display, qty_factor = _validate_line_qty(line, pinfo, issues)
    amount = _validate_line_rate_and_amount(line, pinfo, qty_base, qty_factor, issues)
    return ComputedLine(
        line_id=line.line_id,
        qty_base=qty_base,
        amount_paise=amount,
        qty_display=qty_display,
    )


def _validate_line_product(
    line: DraftLine, ctx: ValidationContext, issues: list[Issue]
) -> ProductInfo | None:
    slot = line.product
    if slot.id is None:
        if slot.options:
            issues.append(
                Issue(
                    code=IssueCode.PRODUCT_AMBIGUOUS,
                    severity=Severity.BLOCKING,
                    path=f"lines.{line.line_id}.product",
                    message=f"Multiple products match '{slot.mention}'.",
                    data={"options": [str(o) for o in slot.options], "mention": slot.mention},
                )
            )
        else:
            issues.append(
                Issue(
                    code=IssueCode.PRODUCT_UNKNOWN,
                    severity=Severity.BLOCKING,
                    path=f"lines.{line.line_id}.product",
                    message=f"Unknown product: {slot.mention or 'missing'}",
                    data={"mention": slot.mention},
                )
            )
        return None

    pinfo = ctx.products.get(slot.id)
    if pinfo is None:
        issues.append(
            Issue(
                code=IssueCode.PRODUCT_UNKNOWN,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.product",
                message="Product is not active or does not exist.",
            )
        )
        return None

    if slot.state == MatchState.LLM_UNVERIFIED:
        issues.append(
            Issue(
                code=IssueCode.PRODUCT_MATCH_UNVERIFIED,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.product",
                message=f"Confirm product match for '{slot.mention}'.",
                data={"product_id": str(slot.id), "mention": slot.mention},
            )
        )
    return pinfo


def _validate_line_qty(
    line: DraftLine, pinfo: ProductInfo | None, issues: list[Issue]
) -> tuple[int | None, str | None, int | None]:
    if "quantity" in line.ungrounded:
        issues.append(
            Issue(
                code=IssueCode.UNGROUNDED_VALUE,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.quantity",
                message="Please confirm the quantity.",
                data={"field": "quantity"},
            )
        )
        return None, None, None
    if line.quantity is None:
        issues.append(
            Issue(
                code=IssueCode.QTY_MISSING,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.quantity",
                message="Quantity is missing.",
            )
        )
        return None, None, None
    if not line.unit:
        issues.append(
            Issue(
                code=IssueCode.UNIT_MISSING,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.unit",
                message="Unit is missing.",
            )
        )
        return None, None, None
    if pinfo is None:
        return None, None, None

    try:
        resolved = resolve_unit(line.unit, pinfo.units)
        qty_dec = Decimal(line.quantity)
        qty_base = to_base(qty_dec, resolved)
        return qty_base, format_quantity(qty_base, pinfo.units), resolved.factor_to_base
    except (DomainError, InvalidOperation) as exc:
        code_str = exc.code if isinstance(exc, DomainError) else "NON_INTEGRAL_QTY"
        details = exc.details if isinstance(exc, DomainError) else {}
        issues.append(
            Issue(
                code=IssueCode(code_str),
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.unit",
                message=str(exc),
                data=details,
            )
        )
        return None, None, None


def _validate_line_rate_and_amount(
    line: DraftLine,
    pinfo: ProductInfo | None,
    qty_base: int | None,
    qty_factor: int | None,
    issues: list[Issue],
) -> int | None:
    if "rate" in line.ungrounded:
        issues.append(
            Issue(
                code=IssueCode.UNGROUNDED_VALUE,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.rate",
                message="Please confirm the rate.",
                data={"field": "rate"},
            )
        )
        return None
    if line.rate_paise is None:
        issues.append(
            Issue(
                code=IssueCode.RATE_MISSING,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.rate",
                message="Rate is missing.",
            )
        )
        return None
    if pinfo is None:
        return None

    rate_unit_str = line.rate_unit or line.unit
    if not rate_unit_str:
        return None
    try:
        resolved_rate = resolve_unit(rate_unit_str, pinfo.units)
    except DomainError as exc:
        issues.append(
            Issue(
                code=IssueCode.RATE_UNIT_INCOMPATIBLE,
                severity=Severity.BLOCKING,
                path=f"lines.{line.line_id}.rate",
                message=str(exc),
            )
        )
        return None

    if qty_base is None or qty_factor is None:
        return None
    return line_amount(line.rate_paise, resolved_rate.factor_to_base, qty_base)


def _validate_payments(
    draft: Draft, total_paise: int | None, issues: list[Issue]
) -> list[PaymentPart]:
    if not draft.payments:
        issues.append(
            Issue(
                code=IssueCode.PAYMENT_MISSING,
                severity=Severity.BLOCKING,
                path="payments",
                message="Payment mode is required.",
            )
        )
        return []

    if draft.kind in (TxnKind.RECEIPT, TxnKind.PAYMENT) and any(
        p.mode == PaymentMode.UDHAAR for p in draft.payments
    ):
        issues.append(
            Issue(
                code=IssueCode.UDHAAR_NOT_ALLOWED,
                severity=Severity.BLOCKING,
                path="payments",
                message="Udhaar is not allowed for receipts or payments.",
            )
        )
        return list(draft.payments)

    remainders = [p for p in draft.payments if p.amount_paise is None]
    if len(remainders) > 1:
        issues.append(
            Issue(
                code=IssueCode.MULTIPLE_REMAINDERS,
                severity=Severity.BLOCKING,
                path="payments",
                message="At most one payment part can be the remainder.",
            )
        )
        return list(draft.payments)

    fixed_sum = sum(p.amount_paise for p in draft.payments if p.amount_paise is not None)
    if total_paise is None:
        return list(draft.payments)

    if fixed_sum > total_paise:
        issues.append(
            Issue(
                code=IssueCode.PAYMENT_EXCEEDS_TOTAL,
                severity=Severity.BLOCKING,
                path="payments",
                message="Payment parts exceed transaction total.",
                data={"excess_paise": fixed_sum - total_paise},
            )
        )
        return list(draft.payments)

    if fixed_sum < total_paise and not remainders:
        issues.append(
            Issue(
                code=IssueCode.PAYMENT_SHORT,
                severity=Severity.BLOCKING,
                path="payments",
                message="Payment parts are less than total.",
                data={"shortfall_paise": total_paise - fixed_sum},
            )
        )
        return list(draft.payments)

    resolved: list[PaymentPart] = []
    for part in draft.payments:
        if part.amount_paise is None:
            resolved.append(PaymentPart(mode=part.mode, amount_paise=total_paise - fixed_sum))
        else:
            resolved.append(part)
    return resolved


def _check_negative_stock(
    draft: Draft,
    computed_lines: list[ComputedLine],
    ctx: ValidationContext,
    issues: list[Issue],
) -> None:
    if draft.kind != TxnKind.SALE:
        return
    requested: dict[UUID, int] = {}
    for line, comp in zip(draft.lines, computed_lines, strict=True):
        if line.product.id is not None and comp.qty_base is not None:
            requested[line.product.id] = requested.get(line.product.id, 0) + comp.qty_base

    for pid, qty in requested.items():
        current = ctx.stock_base.get(pid, 0)
        if current - qty < 0:
            ack_key = f"NEGATIVE_STOCK:{pid}"
            if ack_key in ctx.acknowledged:
                continue
            severity = Severity.WARNING if ctx.allow_negative_with_ack else Severity.BLOCKING
            pinfo = ctx.products.get(pid)
            name = pinfo.name if pinfo else str(pid)
            issues.append(
                Issue(
                    code=IssueCode.NEGATIVE_STOCK,
                    severity=severity,
                    path=f"stock.{pid}",
                    message=f"Insufficient stock for {name}.",
                    data={
                        "product_id": str(pid),
                        "product_name": name,
                        "available_base": current,
                        "requested_base": qty,
                    },
                )
            )


def evaluate(draft: Draft, ctx: ValidationContext) -> Evaluation:
    """Validate a Draft against product, party, and stock context."""
    issues: list[Issue] = []
    _validate_party(draft, ctx, issues)

    computed_lines: list[ComputedLine] = []
    total_paise: int | None = None

    if draft.kind in (TxnKind.SALE, TxnKind.PURCHASE):
        if not draft.lines:
            issues.append(
                Issue(
                    code=IssueCode.EMPTY_DRAFT,
                    severity=Severity.BLOCKING,
                    path="lines",
                    message="Add at least one item.",
                )
            )
        else:
            for line in draft.lines:
                computed_lines.append(_evaluate_line(line, ctx, issues))
            if all(cl.amount_paise is not None for cl in computed_lines):
                total_paise = sum(cl.amount_paise or 0 for cl in computed_lines)
    elif draft.kind in (TxnKind.RECEIPT, TxnKind.PAYMENT):
        if draft.amount_paise is None or draft.amount_paise <= 0:
            issues.append(
                Issue(
                    code=IssueCode.AMOUNT_MISSING,
                    severity=Severity.BLOCKING,
                    path="amount_paise",
                    message="Amount is required.",
                )
            )
        else:
            total_paise = draft.amount_paise

    resolved_payments = _validate_payments(draft, total_paise, issues)
    if draft.kind == TxnKind.SALE:
        _check_negative_stock(draft, computed_lines, ctx, issues)

    priority_map = {code: idx for idx, code in enumerate(ISSUE_PRIORITY)}
    issues.sort(key=lambda iss: priority_map.get(iss.code, 999))

    return Evaluation(
        computed=ComputedDraft(
            lines=computed_lines,
            total_paise=total_paise,
            payments=resolved_payments,
        ),
        issues=issues,
    )
