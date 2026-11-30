"""Shared Hindi/Hinglish cue word lexicon used by fast_path and prompts."""

from __future__ import annotations

import re

FILLER_WORDS: frozenset[str] = frozenset({"ji", "bhai", "bhaiya", "please", "haan ji", "hanji"})

CONFIRM_PHRASES: frozenset[str] = frozenset(
    {"haan", "ha", "haa", "yes", "ok", "okay", "theek hai", "thik hai", "sahi hai", "save", "save karo", "save kar do", "confirm", "pakka", "done", "haan save karo", "ha save karo"}
)

REJECT_PHRASES: frozenset[str] = frozenset({"nahi", "na", "no", "mat karo", "galat"})

CANCEL_PHRASES: frozenset[str] = frozenset({"cancel", "cancel karo", "order cancel"})

PAUSE_PHRASES: frozenset[str] = frozenset({"hold", "hold karo", "pause", "ruko", "baad mein"})

ORDINAL_MAP: dict[str, str] = {
    "pehla": "1",
    "pahla": "1",
    "first": "1",
    "1": "1",
    "ek": "1",
    "pehle wala": "1",
    "pehle wale": "1",
    "pehla wala": "1",
    "doosra": "2",
    "dusra": "2",
    "second": "2",
    "2": "2",
    "do": "2",
    "doosra wala": "2",
    "dusra wala": "2",
    "teesra": "3",
    "third": "3",
    "3": "3",
    "chautha": "4",
    "fourth": "4",
    "4": "4",
}

PAYMENT_MODE_MAP: dict[str, str] = {
    "cash": "CASH",
    "nakad": "CASH",
    "nagad": "CASH",
    "udhaar": "UDHAAR",
    "udhar": "UDHAAR",
    "khate mein": "UDHAAR",
    "credit": "UDHAAR",
    "online": "DIGITAL",
    "upi": "DIGITAL",
    "yupiai": "DIGITAL",
    "phonepe": "DIGITAL",
    "phone pe": "DIGITAL",
    "phon pe": "DIGITAL",
    "gpay": "DIGITAL",
    "g pay": "DIGITAL",
    "google pay": "DIGITAL",
    "gugal pe": "DIGITAL",
    "paytm": "DIGITAL",
    "bank": "DIGITAL",
    "bank transfer": "DIGITAL",
    "baimk tramsaphar": "DIGITAL",
    "neft": "DIGITAL",
    "qr": "DIGITAL",
    "digital": "DIGITAL",
    "digitally": "DIGITAL",
}


def contains_negation(text: str) -> bool:
    """Avoid choosing an option when its mention could be a rejection."""
    return bool(re.search(r"\b(?:not|dont|don t|nahi|nahin|mat|no)\b", text))
