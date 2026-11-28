"""Deterministic Hindi and Hinglish number parser.

Supports digits (with commas/decimals), Devanagari digits, romanised Hindi words 0-100
with common spelling variants, multipliers (sau, hazaar, lakh), and fractions
(paav, aadha, dedh, dhai, sawa, saade, paune).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

_NUM_TOKEN_RE = re.compile(r"^\d+(?:,\d+)*(?:\.\d+)?$")

_BASE_WORDS: dict[str, int] = {
    "shunya": 0,
    "zero": 0,
    "ek": 1,
    "ik": 1,
    "do": 2,
    "teen": 3,
    "tin": 3,
    "char": 4,
    "chaar": 4,
    "panch": 5,
    "paanch": 5,
    "chhe": 6,
    "che": 6,
    "chhah": 6,
    "chheh": 6,
    "saat": 7,
    "sat": 7,
    "aath": 8,
    "ath": 8,
    "nau": 9,
    "no": 9,
    "das": 10,
    "dus": 10,
    "gyarah": 11,
    "gyara": 11,
    "barah": 12,
    "baara": 12,
    "bara": 12,
    "terah": 13,
    "tera": 13,
    "chaudah": 14,
    "chauda": 14,
    "chodah": 14,
    "pandrah": 15,
    "pandra": 15,
    "pandarah": 15,
    "solah": 16,
    "sola": 16,
    "satrah": 17,
    "satra": 17,
    "atharah": 18,
    "athara": 18,
    "attharah": 18,
    "unnis": 19,
    "unees": 19,
    "unnees": 19,
    "bees": 20,
    "bis": 20,
    "ikkis": 21,
    "ikkees": 21,
    "bais": 22,
    "baees": 22,
    "teis": 23,
    "teees": 23,
    "chaubis": 24,
    "chaubees": 24,
    "chobis": 24,
    "pachis": 25,
    "pachchis": 25,
    "pachees": 25,
    "pachchees": 25,
    "chhabbis": 26,
    "chhabees": 26,
    "chabbis": 26,
    "sattais": 27,
    "satais": 27,
    "sattaees": 27,
    "atthais": 28,
    "athais": 28,
    "atthaees": 28,
    "untis": 29,
    "untees": 29,
    "tees": 30,
    "tis": 30,
    "ikattis": 31,
    "iktis": 31,
    "ikatees": 31,
    "battis": 32,
    "batis": 32,
    "battees": 32,
    "taintis": 33,
    "tentis": 33,
    "taintees": 33,
    "chautis": 34,
    "chauntis": 34,
    "chautees": 34,
    "paintis": 35,
    "pentis": 35,
    "paintees": 35,
    "chhattis": 36,
    "chattis": 36,
    "chhattees": 36,
    "saintis": 37,
    "sentis": 37,
    "saintees": 37,
    "adtis": 38,
    "artis": 38,
    "adtees": 38,
    "untalis": 39,
    "untaalis": 39,
    "chalis": 40,
    "chaalis": 40,
    "iktalis": 41,
    "iktaalis": 41,
    "bayalis": 42,
    "byalis": 42,
    "bayaalis": 42,
    "taintalis": 43,
    "tentaalis": 43,
    "taintaalis": 43,
    "chawalis": 44,
    "chauwalis": 44,
    "chavaalis": 44,
    "chalischar": 44,
    "paintalis": 45,
    "pentalis": 45,
    "paintaalis": 45,
    "chhiyalis": 46,
    "chiyalis": 46,
    "chhiyaalis": 46,
    "saintalis": 47,
    "sentalis": 47,
    "saintaalis": 47,
    "adtalis": 48,
    "artalis": 48,
    "adtaalis": 48,
    "unchas": 49,
    "unchaas": 49,
    "pachas": 50,
    "pachaas": 50,
    "ikyawan": 51,
    "ikyavan": 51,
    "ikawan": 51,
    "bawan": 52,
    "baawan": 52,
    "bavan": 52,
    "tirpan": 53,
    "trepan": 53,
    "chauwan": 54,
    "chawan": 54,
    "chauvan": 54,
    "pachpan": 55,
    "pachapan": 55,
    "chhappan": 56,
    "chappan": 56,
    "sattawan": 57,
    "satawan": 57,
    "sattavan": 57,
    "atthawan": 58,
    "athawan": 58,
    "atthavan": 58,
    "unsath": 59,
    "unsat": 59,
    "saath": 60,
    "sath": 60,
    "iksath": 61,
    "iksat": 61,
    "basath": 62,
    "baasath": 62,
    "tirsath": 63,
    "tresath": 63,
    "chausath": 64,
    "chosath": 64,
    "painsath": 65,
    "pensath": 65,
    "chhiyasath": 66,
    "chiyasath": 66,
    "sadsath": 67,
    "sarsath": 67,
    "adsath": 68,
    "arsath": 68,
    "unhattar": 69,
    "unhatar": 69,
    "sattar": 70,
    "satar": 70,
    "ikhattar": 71,
    "ikhatar": 71,
    "bahattar": 72,
    "bahatar": 72,
    "tihattar": 73,
    "tihatar": 73,
    "chauhattar": 74,
    "chohattar": 74,
    "pachhattar": 75,
    "pachhatar": 75,
    "chhihattar": 76,
    "chihattar": 76,
    "sathattar": 77,
    "satattar": 77,
    "athhattar": 78,
    "athattar": 78,
    "unyasi": 79,
    "unasi": 79,
    "unyaasi": 79,
    "assi": 80,
    "asee": 80,
    "ikyasi": 81,
    "ikyaasi": 81,
    "bayasi": 82,
    "bayaasi": 82,
    "byasi": 82,
    "tirasi": 83,
    "tiraasi": 83,
    "chaurasi": 84,
    "choraasi": 84,
    "chauraasi": 84,
    "pachasi": 85,
    "pachaasi": 85,
    "pichasi": 85,
    "chhiyasi": 86,
    "chiyasi": 86,
    "chhiyaasi": 86,
    "satasi": 87,
    "sataasi": 87,
    "sattasi": 87,
    "athasi": 88,
    "athaasi": 88,
    "atthasi": 88,
    "nawasi": 89,
    "navasi": 89,
    "navaasi": 89,
    "nabbe": 90,
    "nabbey": 90,
    "nabbay": 90,
    "ikyanbe": 91,
    "ikyanwe": 91,
    "ikyanave": 91,
    "banbe": 92,
    "baanbe": 92,
    "banave": 92,
    "tiranbe": 93,
    "tiranwe": 93,
    "tiranave": 93,
    "chauranbe": 94,
    "chauranwe": 94,
    "chauraanbe": 94,
    "pachanbe": 95,
    "pachaanbe": 95,
    "pichanbe": 95,
    "chhiyanbe": 96,
    "chiyanbe": 96,
    "sattanbe": 97,
    "satanbe": 97,
    "sattanave": 97,
    "atthanbe": 98,
    "athanbe": 98,
    "atthanave": 98,
    "ninyanbe": 99,
    "ninanbe": 99,
    "ninyaanbe": 99,
}

_MULTIPLIERS: dict[str, int] = {
    "sau": 100,
    "so": 100,
    "hazaar": 1_000,
    "hajar": 1_000,
    "lakh": 100_000,
    "laakh": 100_000,
}

_STANDALONE_FRACTIONS: dict[str, Decimal] = {
    "paav": Decimal("0.25"),
    "pav": Decimal("0.25"),
    "aadha": Decimal("0.5"),
    "adha": Decimal("0.5"),
    "dedh": Decimal("1.5"),
    "dhai": Decimal("2.5"),
    "adhaai": Decimal("2.5"),
    "adhai": Decimal("2.5"),
}

_PREFIX_FRACTIONS: dict[str, Decimal] = {
    "sawa": Decimal("0.25"),
    "sava": Decimal("0.25"),
    "saade": Decimal("0.5"),
    "sade": Decimal("0.5"),
    "sadhe": Decimal("0.5"),
    "paune": Decimal("-0.25"),
    "pone": Decimal("-0.25"),
}


@dataclass(frozen=True)
class NumericSpan:
    """A numeric expression extracted from normalised text."""

    value: Decimal
    start: int
    end: int
    raw: str


def _parse_digit_token(tok: str) -> Decimal | None:
    if not _NUM_TOKEN_RE.match(tok):
        return None
    try:
        return Decimal(tok.replace(",", ""))
    except InvalidOperation:
        return None


def _consume_number_tokens(tokens: list[str], idx: int) -> tuple[Decimal, int] | None:
    """Try to parse a Hindi/digit number starting at tokens[idx]."""
    tok = tokens[idx]

    digit_val = _parse_digit_token(tok)
    if digit_val is not None:
        return _apply_trailing_multiplier(digit_val, tokens, idx + 1)

    if tok in _STANDALONE_FRACTIONS:
        val = _STANDALONE_FRACTIONS[tok]
        return _apply_trailing_multiplier(val, tokens, idx + 1)

    if tok in _PREFIX_FRACTIONS and idx + 1 < len(tokens):
        next_val = _parse_simple_atom(tokens[idx + 1])
        if next_val is not None:
            combined = next_val + _PREFIX_FRACTIONS[tok]
            return _apply_trailing_multiplier(combined, tokens, idx + 2)

    if tok in _BASE_WORDS:
        if _BASE_WORDS[tok] == 1 and idx + 1 < len(tokens) and tokens[idx + 1] in ("paav", "pav"):
            return _apply_trailing_multiplier(Decimal("0.25"), tokens, idx + 2)
        return _parse_compound_words(tokens, idx)

    if tok in _MULTIPLIERS:
        return Decimal(_MULTIPLIERS[tok]), idx + 1

    return None


def _parse_simple_atom(tok: str) -> Decimal | None:
    d = _parse_digit_token(tok)
    if d is not None:
        return d
    if tok in _BASE_WORDS:
        return Decimal(_BASE_WORDS[tok])
    return None


def _apply_trailing_multiplier(
    val: Decimal, tokens: list[str], next_idx: int
) -> tuple[Decimal, int]:
    if next_idx < len(tokens) and tokens[next_idx] in _MULTIPLIERS:
        return val * Decimal(_MULTIPLIERS[tokens[next_idx]]), next_idx + 1
    return val, next_idx


def _parse_compound_words(tokens: list[str], idx: int) -> tuple[Decimal, int]:
    total = Decimal(0)
    current = Decimal(0)
    i = idx
    while i < len(tokens):
        tok = tokens[i]
        if tok in _BASE_WORDS:
            if current > 0:
                break
            current = Decimal(_BASE_WORDS[tok])
            i += 1
        elif tok in _MULTIPLIERS:
            mult = Decimal(_MULTIPLIERS[tok])
            total += (current if current > 0 else Decimal(1)) * mult
            current = Decimal(0)
            i += 1
        elif _parse_digit_token(tok) is not None and current == 0 and total > 0:
            current = Decimal(tok.replace(",", ""))
            i += 1
        else:
            break
    return total + current, i


def extract_numbers(text_norm: str) -> list[NumericSpan]:
    """Extract all numeric spans from normalised Hindi/Hinglish/English text."""
    spans: list[NumericSpan] = []
    matches = list(re.finditer(r"\S+", text_norm))
    tokens = [m.group(0) for m in matches]
    i = 0
    while i < len(tokens):
        parsed = _consume_number_tokens(tokens, i)
        if parsed is None:
            i += 1
            continue
        val, next_i = parsed
        start_pos = matches[i].start()
        end_pos = matches[next_i - 1].end()
        spans.append(
            NumericSpan(value=val, start=start_pos, end=end_pos, raw=text_norm[start_pos:end_pos])
        )
        i = next_i
    return spans


def parse_number(text_norm: str) -> Decimal | None:
    """Parse text only if it is *entirely* one number expression; else None."""
    cleaned = text_norm.strip()
    if not cleaned:
        return None
    spans = extract_numbers(cleaned)
    if len(spans) == 1 and spans[0].start == 0 and spans[0].end == len(cleaned):
        return spans[0].value
    return None
