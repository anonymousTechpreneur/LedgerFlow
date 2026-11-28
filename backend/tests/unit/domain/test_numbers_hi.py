from decimal import Decimal

import pytest

from app.domain.numbers_hi import extract_numbers, parse_number
from app.domain.text import match_key, normalize, phrase_in


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ek", Decimal("1")),
        ("do", Decimal("2")),
        ("teen", Decimal("3")),
        ("chaar", Decimal("4")),
        ("paanch", Decimal("5")),
        ("das", Decimal("10")),
        ("gyarah", Decimal("11")),
        ("bees", Decimal("20")),
        ("pachis", Decimal("25")),
        ("tees", Decimal("30")),
        ("chalis", Decimal("40")),
        ("pachaas", Decimal("50")),
        ("saath", Decimal("60")),
        ("sattar", Decimal("70")),
        ("assi", Decimal("80")),
        ("bayasi", Decimal("82")),
        ("nabbe", Decimal("90")),
        ("ninyanbe", Decimal("99")),
        ("sau", Decimal("100")),
        ("dhai sau", Decimal("250")),
        ("ek hazaar paanch sau", Decimal("1500")),
        ("sawa do", Decimal("2.25")),
        ("saade teen", Decimal("3.5")),
        ("paune chaar", Decimal("3.75")),
        ("dedh", Decimal("1.5")),
        ("ek paav", Decimal("0.25")),
        ("1,250", Decimal("1250")),
        ("12.5", Decimal("12.5")),
    ],
)
def test_parse_number_hindi_variants(raw: str, expected: Decimal) -> None:
    assert parse_number(normalize(raw)) == expected


def test_devanagari_number_and_transliteration() -> None:
    assert parse_number(normalize("पचास")) == Decimal("50")
    assert match_key("chini") == match_key("cheeni")
    assert match_key("daal") == match_key("dal")
    assert phrase_in(normalize("dhai sau rupaye"), "dhai sau")


def test_extract_numbers_in_sentence() -> None:
    spans = extract_numbers(normalize("Ram ko 50 kilo chana dal 82 rupaye kilo"))
    assert [s.value for s in spans] == [Decimal("50"), Decimal("82")]
