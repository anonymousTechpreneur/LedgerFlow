"""Deterministic fast-path grammar for short control utterances and clarification answers."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from app.domain.clarifications import Clarification, ClarificationKind, ValueType
from app.domain.numbers_hi import parse_number
from app.domain.text import normalize
from app.domain.units import canonical_unit
from app.modules.intelligence.lexicon import (
    CANCEL_PHRASES,
    CONFIRM_PHRASES,
    FILLER_WORDS,
    ORDINAL_MAP,
    PAUSE_PHRASES,
    PAYMENT_MODE_MAP,
    REJECT_PHRASES,
    contains_negation,
)
from app.modules.intelligence.schemas import (
    AnswerClarification,
    Confirm,
    CreateFirm,
    CreateParty,
    CreateProduct,
    CreateTransaction,
    EditLine,
    IntentEnvelope,
    Mention,
    Navigate,
    Pay,
    Query,
    RecordMoney,
    Reject,
    SessionControl,
    SetPayments,
    StartItem,
    SwitchFirm,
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


def _draft_correction(cleaned: str) -> IntentEnvelope | None:
    quantity_for_item = re.fullmatch(
        r"change quantity to (\d+(?:\.\d+)?)(?:\s+([a-z]+))?\s+(?:for|of)\s+(.+)",
        cleaned,
    )
    if quantity_for_item:
        amount, unit, product = quantity_for_item.groups()
        canon_unit = canonical_unit(unit) if unit else None
        if unit and not canon_unit:
            return None
        return IntentEnvelope(actions=[EditLine(
            line_ref=product, field="quantity", from_unit=canon_unit,
            to_value=Value(value=Decimal(amount), source_text=amount),
        )])

    quantity = re.fullmatch(
        r"change (\d+(?:\.\d+)?)\s*([a-z]+)\s+(.+?)\s+to\s+"
        r"(\d+(?:\.\d+)?)\s*([a-z]+)",
        cleaned,
    )
    if quantity:
        old, old_unit, product, new, new_unit = quantity.groups()
        unit = canonical_unit(old_unit)
        if unit and unit == canonical_unit(new_unit):
            return IntentEnvelope(actions=[EditLine(
                line_ref=product, field="quantity",
                from_value=Value(value=Decimal(old), source_text=old),
                from_unit=unit,
                to_value=Value(value=Decimal(new), source_text=new),
            )])

    quantity = re.fullmatch(
        r"(?:change (?:quantity of (.+?)|(.+?) quantity) to|"
        r"(.+?) (?:ki|ka) quantity) (\d+(?:\.\d+)?)"
        r"(?:\s*([a-z]+?))?(?: kar do| karo)?",
        cleaned,
    )
    if quantity:
        name, other_name, hindi_name, amount, unit = quantity.groups()
        canon_unit = canonical_unit(unit) if unit else None
        if unit and not canon_unit:
            return None
        return IntentEnvelope(actions=[EditLine(
            line_ref=name or other_name or hindi_name, field="quantity", from_unit=canon_unit,
            to_value=Value(value=Decimal(amount), source_text=amount),
        )])

    rate = re.fullmatch(
        r"change (?:rate (?:of|for) (.+?)|(.+?) rate) to (\d+(?:\.\d+)?)"
        r"(?: rupees| rupaye)?",
        cleaned,
    )
    if rate:
        name, other_name, amount = rate.groups()
        return IntentEnvelope(actions=[EditLine(
            line_ref=name or other_name, field="rate",
            to_value=Value(value=Decimal(amount), source_text=amount),
        )])

    payment = re.fullmatch(
        r"(change payment to|replace all payments with) (\d+(?:\.\d+)?) "
        r"(cash|nakad|nagad|digital|online|upi|phonepe|gpay|paytm|udhaar|udhar|credit)",
        cleaned,
    )
    if payment:
        command, amount, spoken_mode = payment.groups()
        mapped = PAYMENT_MODE_MAP[spoken_mode]
        mode: Literal["CASH", "DIGITAL", "UDHAAR"] = (
            "CASH" if mapped == "CASH" else "DIGITAL" if mapped == "DIGITAL" else "UDHAAR"
        )
        return IntentEnvelope(actions=[SetPayments(
            payments=[Pay(mode=mode, amount=Value(value=Decimal(amount), source_text=amount))],
            replace_all=command == "replace all payments with",
        )])
    return None


def try_fast_path(
    text_norm: str,
    active_session_ready: bool,
    has_active_session: bool,
    open_clarification: Clarification | None,
    active_session_paused: bool = False,
) -> IntentEnvelope | None:
    """Match whole normalised utterance against deterministic patterns (0 LLM calls).

    Returns:
        IntentEnvelope on exact match, or None to fall through to LLM.
    """
    cleaned = _strip_fillers(text_norm)
    if not cleaned:
        return None

    if has_active_session and not active_session_paused:
        correction = _draft_correction(cleaned)
        if correction:
            return correction

    if open_clarification is None:
        if cleaned in {"add item", "add another item", "ek aur item", "aur item add karo"}:
            return IntentEnvelope(actions=[StartItem()])
        transactions: dict[str, Literal["SALE", "PURCHASE"]] = {
            "new sale": "SALE",
            "start sale": "SALE",
            "nayi bikri": "SALE",
            "new purchase": "PURCHASE",
            "start purchase": "PURCHASE",
            "nayi kharid": "PURCHASE",
        }
        if cleaned in transactions:
            return IntentEnvelope(actions=[CreateTransaction(kind=transactions[cleaned])])
        money: dict[str, Literal["RECEIPT", "PAYMENT"]] = {
            "new receipt": "RECEIPT",
            "payment received": "RECEIPT",
            "new payment": "PAYMENT",
            "payment made": "PAYMENT",
        }
        if cleaned in money:
            return IntentEnvelope(actions=[RecordMoney(kind=money[cleaned])])
        if cleaned in {"add firm", "new firm", "create firm", "nayi firm", "naya firm"}:
            return IntentEnvelope(actions=[CreateFirm()])
        if cleaned in {"add customer", "add supplier", "add party", "new customer", "new supplier"}:
            return IntentEnvelope(actions=[CreateParty()])
        if cleaned in {"add product", "new product", "naya product", "nay product"}:
            return IntentEnvelope(actions=[CreateProduct()])
        destinations: dict[
            str, Literal["HOME", "BALANCES", "INVENTORY", "HISTORY", "REPORTS", "SETTINGS"]
        ] = {
            "home": "HOME", "home kholo": "HOME", "dashboard": "HOME",
            "ledger": "BALANCES", "ledger kholo": "BALANCES", "balances": "BALANCES",
            "stock": "INVENTORY", "inventory": "INVENTORY", "inventory kholo": "INVENTORY",
            "history": "HISTORY", "history kholo": "HISTORY", "transactions": "HISTORY",
            "reports": "REPORTS", "reports kholo": "REPORTS", "report kholo": "REPORTS",
            "settings": "SETTINGS", "settings kholo": "SETTINGS",
        }
        if cleaned in destinations:
            return IntentEnvelope(actions=[Navigate(destination=destinations[cleaned])])
        party_ledger = re.fullmatch(r"(.{1,80}) (?:ka|ki) ledger kholo", cleaned)
        if party_ledger:
            return IntentEnvelope(actions=[
                Navigate(destination="BALANCES", party=Mention(mention=party_ledger.group(1)))
            ])
        product_view = re.fullmatch(r"(.{1,80}) (?:ka|ki) (?:stock|product) kholo", cleaned)
        if product_view:
            return IntentEnvelope(actions=[
                Navigate(destination="INVENTORY", product=Mention(mention=product_view.group(1)))
            ])
        if cleaned in {"current stock", "show current stock", "show stock", "stock levels"}:
            return IntentEnvelope(actions=[Query(template="STOCK_LEVEL")])
        stock = re.fullmatch(
            r"(.{1,80}) (?:ka|ki) (?:kitna )?stock (?:bacha hai|hai|batao)", cleaned,
        )
        if stock:
            return IntentEnvelope(actions=[
                Query(template="STOCK_LEVEL", product=Mention(mention=stock.group(1)))
            ])
        balance = re.fullmatch(
            r"(.{1,80}) (?:ka|ki) (?:balance|hisab) (?:batao|hai)", cleaned,
        )
        if balance:
            return IntentEnvelope(actions=[
                Query(template="PARTY_BALANCE", party=Mention(mention=balance.group(1)))
            ])
        if cleaned in {"switch firm", "change firm", "dusri firm", "firm badlo"}:
            return IntentEnvelope(actions=[SwitchFirm()])
        named_firm = re.fullmatch(r"(.{1,80}) (?:par|pe) switch karo", cleaned)
        if named_firm:
            return IntentEnvelope(actions=[SwitchFirm(firm=Mention(mention=named_firm.group(1)))])
        reports: dict[str, tuple[Literal["SALES_SUMMARY", "PURCHASE_SUMMARY"], Literal["TODAY", "LAST_MONTH"]]] = {
            "pichhle mahine ki total sales batao": ("SALES_SUMMARY", "LAST_MONTH"),
            "pichle mahine ki total sales batao": ("SALES_SUMMARY", "LAST_MONTH"),
            "last month sales": ("SALES_SUMMARY", "LAST_MONTH"),
            "last month purchases": ("PURCHASE_SUMMARY", "LAST_MONTH"),
            "today sales": ("SALES_SUMMARY", "TODAY"),
            "today purchases": ("PURCHASE_SUMMARY", "TODAY"),
        }
        if cleaned in reports:
            template, period = reports[cleaned]
            return IntentEnvelope(actions=[Query(template=template, period=period)])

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

    if (open_clarification is None or active_session_paused) and cleaned in {
        "resume", "resume order", "resume order karo", "order resume karo",
        "pichhla order resume karo", "pichla order resume karo",
    }:
        return IntentEnvelope(actions=[SessionControl(action="RESUME")])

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
            index = int(ORDINAL_MAP[cleaned]) - 1
            if 0 <= index < len(clar.options):
                return AnswerClarification(option_key=clar.options[index].key)
            return None
        payment_answer = re.fullmatch(
            r"(?:payment )?(.+?)(?: se| par| kar do| karo)?", cleaned,
        )
        spoken_mode = payment_answer.group(1) if payment_answer else ""
        if spoken_mode in PAYMENT_MODE_MAP:
            key = PAYMENT_MODE_MAP[spoken_mode]
            if any(option.key == key for option in clar.options):
                return AnswerClarification(option_key=key)
        if not contains_negation(cleaned):
            candidates = set()
            for option in clar.options:
                if option.key == "new":
                    continue
                label = normalize(option.label.split(" (", 1)[0])
                if label and re.search(rf"(?<!\w){re.escape(label)}(?!\w)", cleaned):
                    candidates.add(option.key)
                for phrase, mode in PAYMENT_MODE_MAP.items():
                    if mode == option.key and re.search(
                        rf"(?<!\w){re.escape(phrase)}(?!\w)", cleaned,
                    ):
                        candidates.add(option.key)
            if len(candidates) == 1:
                return AnswerClarification(option_key=candidates.pop())
        matches = [
            option for option in clar.options
            if normalize(option.label) == cleaned or normalize(option.key) == cleaned
        ]
        if len(matches) == 1:
            return AnswerClarification(option_key=matches[0].key)

    if clar.kind == ClarificationKind.PROVIDE_VALUE and clar.expects in (
        ValueType.RATE,
        ValueType.AMOUNT,
        ValueType.QUANTITY,
        ValueType.PACK_SIZE,
    ):
        num = parse_number(cleaned)
        if num is not None:
            return AnswerClarification(value=Value(value=num, source_text=cleaned))

        money = re.fullmatch(r"(?:rupaye )?(.+?)(?: rupaye| rupees?)?", cleaned)
        if money:
            num = parse_number(money.group(1))
            if num is not None:
                return AnswerClarification(value=Value(value=num, source_text=money.group(1)))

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

    if clar.resume.get("issue_code") in ("UNIT_MISSING", "UNIT_UNKNOWN", "UNIT_INCOMPATIBLE"):
        if canonical_unit(cleaned):
            return AnswerClarification(text=cleaned)
        m = _VALUE_UNIT_RE.match(cleaned)
        if m:
            num_part = (m.group(1) or m.group(3) or "").strip()
            unit_part = (m.group(2) or m.group(4) or "").strip()
            num, unit = parse_number(num_part), canonical_unit(unit_part)
            if num is not None and unit is not None:
                return AnswerClarification(value=Value(value=num, source_text=num_part), unit=unit)

    return None
