"""Guards for IntentEnvelope: ref allowlist check and numeric grounding verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.core.logging import get_logger
from app.domain.numbers_hi import NumericSpan, parse_number
from app.domain.text import normalize, phrase_in
from app.modules.intelligence.schemas import (
    AddItems,
    AnswerClarification,
    CreateTransaction,
    EditLine,
    IntentEnvelope,
    Item,
    Mention,
    Pay,
    Query,
    RecordMoney,
    SessionControl,
    SetParty,
    SetPayments,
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


def _is_grounded(val: Value, text_norm: str, spans: list[NumericSpan]) -> bool:
    src_norm = normalize(val.source_text)
    if not src_norm:
        return False
    if not phrase_in(text_norm, src_norm):
        return False
    parsed = parse_number(src_norm)
    if parsed is not None and parsed == Decimal(val.value):
        return True
    return any(sp.value == Decimal(val.value) and src_norm in sp.raw for sp in spans)


def apply_guards(
    envelope: IntentEnvelope,
    text_norm: str,
    spans: list[NumericSpan],
    ref_map: RefMap,
) -> GuardResult:
    """Validate all shortlist refs and numeric source_text grounding."""
    env = envelope.model_copy(deep=True)
    ungrounded = set(env.uncertain_fields)

    for idx, act in enumerate(env.actions):
        prefix = f"actions[{idx}]"
        if isinstance(act, CreateTransaction):
            _check_mention(act.firm, ref_map, "firm")
            _check_mention(act.party, ref_map, "party")
            _guard_items(act.items, f"{prefix}.items", text_norm, spans, ref_map, ungrounded)
            _guard_payments(act.payments, f"{prefix}.payments", text_norm, spans, ungrounded)
        elif isinstance(act, AddItems):
            _guard_items(act.items, f"{prefix}.items", text_norm, spans, ref_map, ungrounded)
        elif isinstance(act, EditLine):
            if act.to_value and not _is_grounded(act.to_value, text_norm, spans):
                ungrounded.add(f"{prefix}.to_value")
                act.to_value = None
        elif isinstance(act, SetParty):
            _check_mention(act.party, ref_map, "party")
        elif isinstance(act, SetPayments):
            _guard_payments(act.payments, f"{prefix}.payments", text_norm, spans, ungrounded)
        elif isinstance(act, RecordMoney):
            _check_mention(act.party, ref_map, "party")
            if act.amount and not _is_grounded(act.amount, text_norm, spans):
                ungrounded.add(f"{prefix}.amount")
                act.amount = None
        elif isinstance(act, (SessionControl, UndoLast)):
            _check_mention(act.party, ref_map, "party")
        elif isinstance(act, Query):
            _check_mention(act.party, ref_map, "party")
            _check_mention(act.product, ref_map, "product")
        elif isinstance(act, AnswerClarification):
            if act.value and not _is_grounded(act.value, text_norm, spans):
                ungrounded.add(f"{prefix}.value")
                act.value = None

    return GuardResult(envelope=env, ungrounded_paths=ungrounded)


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
        if pay.amount and not _is_grounded(pay.amount, text_norm, spans):
            ungrounded.add(f"{prefix}[{i}].amount")
            pay.amount = None
