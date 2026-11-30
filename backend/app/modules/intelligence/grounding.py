"""Guards for IntentEnvelope: ref allowlist check and numeric grounding verification."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.logging import get_logger
from app.domain.clarifications import Clarification
from app.domain.numbers_hi import NumericSpan, extract_numbers, parse_number
from app.domain.text import normalize
from app.domain.units import canonical_unit
from app.modules.intelligence.lexicon import PAYMENT_MODE_MAP
from app.modules.intelligence.schemas import (
    AddItems,
    AnswerClarification,
    Confirm,
    CreateTransaction,
    EditLine,
    IntentEnvelope,
    Item,
    Mention,
    Navigate,
    Pay,
    Query,
    RecordMoney,
    RemoveLine,
    SessionControl,
    SetParty,
    SetPayments,
    SwitchFirm,
    Unclear,
    UndoLast,
    Value,
)
from app.modules.intelligence.shortlist import RefMap

log = get_logger(__name__)


@dataclass
class GuardResult:
    """Sanitised IntentEnvelope plus paths of fields that failed grounding."""

    envelope: IntentEnvelope
    ungrounded_paths: set[str] = field(default_factory=set)


def _check_mention(m: Mention | None, ref_map: RefMap, kind: str) -> None:
    if m is None or m.ref is None:
        return
    valid = (
        (kind == "product" and m.ref in ref_map.products)
        or (kind == "party" and m.ref in ref_map.parties)
        or (kind == "firm" and m.ref in ref_map.firms)
    )
    if not valid:
        log.warning("guard.unknown_ref", ref=m.ref, kind=kind)
        m.ref = None


def _guard_party_mention(
    mention: Mention | None, text_norm: str, path: str, ungrounded: set[str]
) -> None:
    if mention is None:
        return
    name = normalize(mention.mention)
    if not name or not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text_norm):
        ungrounded.add(path)


def _is_grounded(val: Value, text_norm: str, spans: list[NumericSpan]) -> bool:
    src_norm = normalize(val.source_text)
    if not src_norm:
        return False
    if not re.search(rf"(?<![\w.]){re.escape(src_norm)}(?![\w.])", text_norm):
        return False
    parsed = parse_number(src_norm)
    if parsed is not None and parsed == Decimal(val.value):
        return True
    source_spans = extract_numbers(src_norm)
    if len(source_spans) == 1 and source_spans[0].start == 0:
        span = source_spans[0]
        suffix = src_norm[span.end:].strip()
        suffix_words = suffix.split()
        currency_unit = (
            len(suffix_words) in (2, 3)
            and suffix_words[0] == "rupaye"
            and (len(suffix_words) == 2 or suffix_words[1] in ("per", "prati"))
            and canonical_unit(suffix_words[-1]) is not None
        )
        if span.value == Decimal(val.value) and (
            suffix == "rupaye" or canonical_unit(suffix) or currency_unit
        ):
            return True
    return any(sp.value == Decimal(val.value) and src_norm in sp.raw for sp in spans)


def _payment_mode_grounded(mode: str, text_norm: str) -> bool:
    return any(
        mapped == mode and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text_norm)
        for phrase, mapped in PAYMENT_MODE_MAP.items()
    )


def _unit_grounded(unit: str, text_norm: str) -> bool:
    canonical = canonical_unit(unit)
    if canonical:
        return any(canonical_unit(word) == canonical for word in re.findall(r"\w+", text_norm))
    name = normalize(unit)
    return bool(name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text_norm))


def _clarification_problem(
    answer: AnswerClarification, text_norm: str, spans: list[NumericSpan],
    clarification: Clarification | None,
) -> str | None:
    if answer.option_key is not None or (clarification is not None and clarification.options):
        return "Clarification choice was not explicitly recognized."
    if answer.text:
        text = normalize(answer.text)
        if not text or not re.search(rf"(?<![\w.]){re.escape(text)}(?![\w.])", text_norm):
            return "Clarification text was not grounded."
    if answer.unit and not _unit_grounded(answer.unit, text_norm):
        return "Clarification unit was not grounded."
    if answer.value and not _is_grounded(answer.value, text_norm, spans):
        return "Clarification number was not grounded."
    return None


def apply_guards(
    envelope: IntentEnvelope,
    text_norm: str,
    spans: list[NumericSpan],
    ref_map: RefMap,
    clarification: Clarification | None = None,
) -> GuardResult:
    """Validate all shortlist refs and numeric source_text grounding."""
    env = envelope.model_copy(deep=True)
    ungrounded = set(env.uncertain_fields)
    transaction_items: list[tuple[str, Item]] = []

    for idx, act in enumerate(env.actions):
        prefix = f"actions[{idx}]"
        if isinstance(act, Confirm):
            return GuardResult(envelope=IntentEnvelope(actions=[
                Unclear(reason="Confirmation was not explicitly recognized.")
            ]))
        if isinstance(act, CreateTransaction):
            _check_mention(act.firm, ref_map, "firm")
            _guard_party_mention(act.firm, text_norm, f"{prefix}.firm", ungrounded)
            _check_mention(act.party, ref_map, "party")
            _guard_party_mention(act.party, text_norm, f"{prefix}.party", ungrounded)
            _guard_items(act.items, f"{prefix}.items", text_norm, spans, ref_map, ungrounded)
            transaction_items.extend(
                (f"{prefix}.items[{i}]", item) for i, item in enumerate(act.items)
            )
            _guard_payments(act.payments, f"{prefix}.payments", text_norm, spans, ungrounded)
            invalid_payments = False
            for i in range(len(act.payments)):
                payment_prefix = f"{prefix}.payments[{i}]"
                invalid_paths = {
                    path for path in ungrounded if path.startswith(f"{payment_prefix}.")
                }
                if invalid_paths:
                    ungrounded.difference_update(invalid_paths)
                    invalid_payments = True
            if invalid_payments:
                act.payments = []
        elif isinstance(act, AddItems):
            _guard_items(act.items, f"{prefix}.items", text_norm, spans, ref_map, ungrounded)
            transaction_items.extend(
                (f"{prefix}.items[{i}]", item) for i, item in enumerate(act.items)
            )
        elif isinstance(act, EditLine):
            _guard_line_ref(act.line_ref, text_norm, f"{prefix}.line_ref", ungrounded)
            if act.from_value and not _is_grounded(act.from_value, text_norm, spans):
                ungrounded.add(f"{prefix}.from_value")
                act.from_value = None
            if act.from_unit and not _unit_grounded(act.from_unit, text_norm):
                ungrounded.add(f"{prefix}.from_unit")
                act.from_unit = None
            if act.to_value and not _is_grounded(act.to_value, text_norm, spans):
                ungrounded.add(f"{prefix}.to_value")
                act.to_value = None
            if act.field == "unit" and act.to_text and not _unit_grounded(act.to_text, text_norm):
                ungrounded.add(f"{prefix}.to_text")
                act.to_text = None
        elif isinstance(act, RemoveLine):
            _guard_line_ref(act.line_ref, text_norm, f"{prefix}.line_ref", ungrounded)
        elif isinstance(act, SetParty):
            _check_mention(act.party, ref_map, "party")
            _guard_party_mention(act.party, text_norm, f"{prefix}.party", ungrounded)
        elif isinstance(act, SetPayments):
            if act.replace_all and not re.match(
                r"^replace all payments (?:with|to)\b", text_norm
            ):
                act.replace_all = False
            _guard_payments(act.payments, f"{prefix}.payments", text_norm, spans, ungrounded)
        elif isinstance(act, RecordMoney):
            _check_mention(act.party, ref_map, "party")
            _guard_party_mention(act.party, text_norm, f"{prefix}.party", ungrounded)
            if act.amount and not _is_grounded(act.amount, text_norm, spans):
                ungrounded.add(f"{prefix}.amount")
                act.amount = None
            if act.mode and not _payment_mode_grounded(act.mode, text_norm):
                ungrounded.add(f"{prefix}.mode")
                act.mode = None
        elif isinstance(act, (SessionControl, UndoLast)):
            _check_mention(act.party, ref_map, "party")
            _guard_party_mention(act.party, text_norm, f"{prefix}.party", ungrounded)
        elif isinstance(act, Query):
            _check_mention(act.party, ref_map, "party")
            _guard_party_mention(act.party, text_norm, f"{prefix}.party", ungrounded)
            _check_mention(act.product, ref_map, "product")
            _guard_party_mention(act.product, text_norm, f"{prefix}.product", ungrounded)
        elif isinstance(act, SwitchFirm):
            _check_mention(act.firm, ref_map, "firm")
            _guard_party_mention(act.firm, text_norm, f"{prefix}.firm", ungrounded)
        elif isinstance(act, Navigate):
            _check_mention(act.party, ref_map, "party")
            _guard_party_mention(act.party, text_norm, f"{prefix}.party", ungrounded)
            _check_mention(act.product, ref_map, "product")
            _guard_party_mention(act.product, text_norm, f"{prefix}.product", ungrounded)
        elif isinstance(act, AnswerClarification):
            problem = _clarification_problem(act, text_norm, spans, clarification)
            if problem:
                return GuardResult(envelope=IntentEnvelope(actions=[Unclear(reason=problem)]))

    if len(transaction_items) > 1:
        _guard_item_attribution(transaction_items, text_norm, spans, ungrounded)
    return GuardResult(envelope=env, ungrounded_paths=ungrounded)


def _guard_line_ref(ref: str, text_norm: str, path: str, ungrounded: set[str]) -> None:
    name = normalize(ref)
    if name == "last" and re.search(r"(?<!\w)(?:last|pichla|pichhla|aakhri)(?!\w)", text_norm):
        return
    if not name or not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text_norm):
        ungrounded.add(path)


def _guard_item_attribution(
    items: list[tuple[str, Item]], text_norm: str, spans: list[NumericSpan],
    ungrounded: set[str],
) -> None:
    clauses = re.split(r"\s+(?:and|aur|plus)\s+", text_norm)
    for path, item in items:
        name = normalize(item.product.mention)
        matching = [
            clause for clause in clauses
            if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", clause)
        ]
        clause = matching[0] if len(matching) == 1 else ""
        if clause:
            names_in_clause = sum(
                bool(other_name and re.search(rf"(?<!\w){re.escape(other_name)}(?!\w)", clause))
                for _, other in items
                if (other_name := normalize(other.product.mention))
            )
            if names_in_clause != 1:
                clause = ""
        if item.quantity and not _is_grounded(item.quantity, clause, spans):
            ungrounded.add(f"{path}.quantity")
            item.quantity = None
        if item.unit and not _unit_grounded(item.unit, clause):
            ungrounded.add(f"{path}.unit")
            item.unit = None
        if item.rate and not _is_grounded(item.rate, clause, spans):
            ungrounded.add(f"{path}.rate")
            item.rate = None
        if item.rate_unit and not _unit_grounded(item.rate_unit, clause):
            ungrounded.add(f"{path}.rate")
            item.rate = None
            item.rate_unit = None


def _guard_items(
    items: list[Item],
    prefix: str,
    text_norm: str,
    spans: list[NumericSpan],
    ref_map: RefMap,
    ungrounded: set[str],
) -> None:
    for i, item in enumerate(items):
        _check_mention(item.product, ref_map, "product")
        _guard_party_mention(item.product, text_norm, f"{prefix}[{i}].product", ungrounded)
        if item.unit and not _unit_grounded(item.unit, text_norm):
            ungrounded.add(f"{prefix}[{i}].unit")
            item.unit = None
        if item.rate_unit and not _unit_grounded(item.rate_unit, text_norm):
            ungrounded.add(f"{prefix}[{i}].rate")
            item.rate = None
            item.rate_unit = None
        if item.quantity and not _is_grounded(item.quantity, text_norm, spans):
            ungrounded.add(f"{prefix}[{i}].quantity")
            item.quantity = None
        if item.rate and not _is_grounded(item.rate, text_norm, spans):
            ungrounded.add(f"{prefix}[{i}].rate")
            item.rate = None


def _guard_payments(
    payments: list[Pay],
    prefix: str,
    text_norm: str,
    spans: list[NumericSpan],
    ungrounded: set[str],
) -> None:
    for i, pay in enumerate(payments):
        if not _payment_mode_grounded(pay.mode, text_norm):
            ungrounded.add(f"{prefix}[{i}].mode")
        if pay.amount and not _is_grounded(pay.amount, text_norm, spans):
            ungrounded.add(f"{prefix}[{i}].amount")
            pay.amount = None
