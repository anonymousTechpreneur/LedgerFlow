"""Deterministic fast-path grammar for short control utterances and clarification answers."""

from __future__ import annotations

import re

from app.domain.clarifications import Clarification, ClarificationKind, ValueType
from app.domain.numbers_hi import parse_number
from app.domain.units import canonical_unit
from app.modules.intelligence.lexicon import (
    CANCEL_PHRASES,
    CONFIRM_PHRASES,
    FILLER_WORDS,
    ORDINAL_MAP,
    PAUSE_PHRASES,
    PAYMENT_MODE_MAP,
    REJECT_PHRASES,
)
from app.modules.intelligence.schemas import (
    AnswerClarification,
    Confirm,
    IntentEnvelope,
    Reject,
    SessionControl,
    Value,
)

_VALUE_UNIT_RE = re.compile(
    r"^(.+?)\s*(?:rupaye|rs\.?|ka|ki|per|/)\s*([a-zA-Z]+)$|^(.+?)\s+([a-zA-Z]+)$"
)


def _strip_fillers(text_norm: str) -> str:
    tokens = text_norm.split()
    while tokens and tokens[0] in FILLER_WORDS:
        tokens.pop(0)
    while tokens and tokens[-1] in FILLER_WORDS:
        tokens.pop()
    return " ".join(tokens)


def try_fast_path(
    text_norm: str,
    active_session_ready: bool,
    has_active_session: bool,
    open_clarification: Clarification | None,
) -> IntentEnvelope | None:
    """Match whole normalised utterance against deterministic patterns (0 LLM calls).

    Returns:
        IntentEnvelope on exact match, or None to fall through to LLM.
    """
    cleaned = _strip_fillers(text_norm)
    if not cleaned:
        return None

    if open_clarification is not None:
        ans = _try_clarification_answer(cleaned, open_clarification)
        if ans is not None:
            return IntentEnvelope(actions=[ans])

    if cleaned in CONFIRM_PHRASES and active_session_ready:
        return IntentEnvelope(actions=[Confirm()])

    if cleaned in CANCEL_PHRASES and has_active_session:
        return IntentEnvelope(actions=[SessionControl(action="CANCEL")])

    if cleaned in PAUSE_PHRASES and has_active_session:
        return IntentEnvelope(actions=[SessionControl(action="PAUSE")])

    if cleaned in REJECT_PHRASES and open_clarification is not None:
        return IntentEnvelope(actions=[Reject()])

    return None


def _try_clarification_answer(
    cleaned: str, clar: Clarification
) -> AnswerClarification | None:
    if clar.kind in (ClarificationKind.CONFIRM_MATCH, ClarificationKind.CONFIRM_ACTION):
        if cleaned in CONFIRM_PHRASES:
            return AnswerClarification(option_key="yes")
        if cleaned in REJECT_PHRASES:
            return AnswerClarification(option_key="no")

    if clar.kind == ClarificationKind.CHOOSE_ONE:
        if cleaned in ORDINAL_MAP:
            return AnswerClarification(option_key=ORDINAL_MAP[cleaned])
        if cleaned in PAYMENT_MODE_MAP:
            return AnswerClarification(option_key=PAYMENT_MODE_MAP[cleaned])

    if clar.kind == ClarificationKind.PROVIDE_VALUE and clar.expects in (
        ValueType.RATE,
        ValueType.AMOUNT,
        ValueType.QUANTITY,
        ValueType.PACK_SIZE,
    ):
        num = parse_number(cleaned)
        if num is not None:
            return AnswerClarification(value=Value(value=num, source_text=cleaned))

        m = _VALUE_UNIT_RE.match(cleaned)
        if m:
            num_part = (m.group(1) or m.group(3) or "").strip()
            unit_part = (m.group(2) or m.group(4) or "").strip()
            num = parse_number(num_part)
            canon_u = canonical_unit(unit_part)
            if num is not None and canon_u is not None:
                return AnswerClarification(
                    value=Value(value=num, source_text=num_part),
                    unit=canon_u,
                )

    return None
