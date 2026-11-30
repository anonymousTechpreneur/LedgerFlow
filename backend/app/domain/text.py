"""Text normalisation, Devanagari-to-Latin transliteration, and fuzzy phrase helpers."""

from __future__ import annotations

import re
import unicodedata

from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate
from rapidfuzz import fuzz

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]+")
_RUPEE_SYM_RE = re.compile(r"₹|(?<![a-z])rs\.?(?![a-z])", re.IGNORECASE)
_ATTACHED_UNIT_RE = re.compile(
    r"(?<=\d)(?=(?:kgs?|gms?|grams?|ml|ltrs?|litres?|liters?|pcs?|pieces?)\b)",
    re.IGNORECASE,
)
_DIGIT_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
_PUNCT_RE = re.compile(r"[^\w\s.]")
_DOT_NON_NUM_RE = re.compile(r"(?<!\d)\.|\.(?!\d)")
_SPACE_RE = re.compile(r"\s+")
_DOUBLE_LETTER_RE = re.compile(r"([a-z])\1+")
_TRAILING_H_RE = re.compile(r"([bcdfgjklmnpqrstvwxyz])h\b")
_SCHWA_END_RE = re.compile(r"([bcdfghjklmnpqrstvwxyz])a$")


def _transliterate_devanagari(text: str) -> str:
    """Transliterate Devanagari spans to simplified lowercase ITRANS-like Latin."""

    def _repl(match: re.Match[str]) -> str:
        itrans = str(transliterate(match.group(0), sanscript.DEVANAGARI, sanscript.ITRANS)).lower()
        if len(itrans) > 2:
            itrans = _SCHWA_END_RE.sub(r"\1", itrans)
        return itrans

    return _DEVANAGARI_RE.sub(_repl, text)


def normalize(text: str) -> str:
    """Normalise Hindi/Hinglish/English text for deterministic parsing and grounding.

    Applies NFKC, Devanagari-to-Latin transliteration, rupee symbol replacement,
    punctuation stripping (preserving decimal points in numbers), and whitespace collapse.
    """
    s = unicodedata.normalize("NFKC", text)
    s = _RUPEE_SYM_RE.sub(" rupaye ", s)
    s = _DIGIT_COMMA_RE.sub("", s)
    s = _transliterate_devanagari(s)
    s = s.lower()
    s = _ATTACHED_UNIT_RE.sub(" ", s)
    s = _PUNCT_RE.sub(" ", s)
    s = _DOT_NON_NUM_RE.sub(" ", s)
    return _SPACE_RE.sub(" ", s).strip()


def match_key(text: str) -> str:
    """Fold phonetic spelling variants for entity matching (e.g. 'cheeni' == 'chini')."""
    s = normalize(text)
    s = s.replace("aa", "a").replace("ee", "i").replace("ii", "i")
    s = s.replace("oo", "u").replace("uu", "u")
    s = s.replace("w", "v").replace("z", "j").replace("ph", "f").replace("q", "k")
    s = _DOUBLE_LETTER_RE.sub(r"\1", s)
    s = _TRAILING_H_RE.sub(r"\1", s)
    return _SPACE_RE.sub(" ", s).strip()


def phrase_in(haystack_norm: str, phrase: str, min_score: int = 90) -> bool:
    """Return True if phrase (by match_key) appears in normalised haystack."""
    p_key = match_key(phrase)
    h_key = match_key(haystack_norm)
    if not p_key or not h_key:
        return False
    if p_key in h_key:
        return True
    return float(fuzz.partial_ratio(p_key, h_key)) >= float(min_score)
