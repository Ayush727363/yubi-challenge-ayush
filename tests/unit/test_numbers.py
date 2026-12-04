"""Number normalization: table-driven cases plus a round trip through an independent writer."""

from decimal import Decimal
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.normalize import normalize
from callguard.normalize.number_words import AMBIGUOUS, HINDI_NUMBERS, SMALL
from callguard.normalize.numbers import find_numbers


def values(text: str) -> list[str]:
    """Return the numbers found in a raw utterance, as plain strings."""
    return [f"{token.value.normalize():f}" for token in normalize(text).numbers]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # English words
        ("fourteen point five", ["14.5"]),
        ("fourteen point two five percent", ["14.25"]),
        ("fourteen point twenty five percent", ["14.25"]),
        ("fourteen and a half percent", ["14.5"]),
        ("half percent", ["0.5"]),
        ("zero", ["0"]),
        ("twelve thousand four hundred ninety nine", ["12499"]),
        ("twelve thousand four hundred and ninety-nine", ["12499"]),
        ("twelve hundred", ["1200"]),
        ("a hundred", ["100"]),
        ("a lakh rupees", ["100000"]),
        ("two lakh forty five thousand", ["245000"]),
        ("one point two crore", ["12000000"]),
        ("five hundred two thousand", ["502000"]),
        ("three million", ["3000000"]),
        ("twelve thousand four ninety nine", ["12499"]),
        ("twelve thousand two fifty", ["12250"]),
        ("four ninety nine rupees", ["499"]),
        ("four ninety nine", ["4", "99"]),
        # Romanized Hindi
        ("bara hazaar", ["12000"]),
        ("bara", []),
        ("chaudah", ["14"]),
        ("barah hazaar char sau ninyanve", ["12499"]),
        ("ek sau pachees", ["125"]),
        ("do lakh pachaas hazaar paanch sau", ["250500"]),
        ("teen crore bees lakh", ["32000000"]),
        ("ek sau saath", ["160"]),
        ("saath hazaar", ["60000"]),
        ("paintalis hazaar", ["45000"]),
        # Hindi fractions
        ("saade chaudah", ["14.5"]),
        ("saade teen lakh", ["350000"]),
        ("saade barah hazaar", ["12500"]),
        ("dedh", ["1.5"]),
        ("dedh lakh", ["150000"]),
        ("dhai hazaar", ["2500"]),
        ("sava teen", ["3.25"]),
        ("sava lakh", ["125000"]),
        ("sava sau", ["125"]),
        ("paune do", ["1.75"]),
        ("paune do lakh", ["175000"]),
        ("paune lakh", ["75000"]),
        ("saade 14 percent", ["14.5"]),
        # Digits, grouping and mixtures
        ("₹2,45,000", ["245000"]),
        ("Rs 245,000", ["245000"]),
        ("1,20,00,000", ["12000000"]),
        ("12,499.50", ["12499.5"]),
        ("2,4,5", ["2", "4", "5"]),
        ("1,2,45,000", ["1", "2", "45", "0"]),
        ("1.2 crore", ["12000000"]),
        ("1.2cr", ["12000000"]),
        ("2.5L", ["250000"]),
        ("12k", ["12000"]),
        ("twelve thousand 499", ["12499"]),
        ("2 lakh 45 hazaar", ["245000"]),
        ("2 lakh 45,000", ["245000"]),
        ("14½%", ["14.5"]),
        ("१४ percent", ["14"]),
        ("Rs.500", ["500"]),
        # Boundaries: separate numbers must stay separate
        ("nine eight", ["9", "8"]),
        ("5000 das tareekh", ["5000", "10"]),
        ("paanch hazaar das tareekh ko", ["5000", "10"]),
        ("paanch sau do baje", ["500", "2"]),
        ("teen hazaar do percent", ["3000", "2"]),
        ("five thousand and two months", ["5000", "2"]),
        ("two thousand three lakh", ["2000", "300000"]),
        ("five hundred, two hundred", ["500", "200"]),
        ("do teen din", ["2", "3"]),
        # Words that are numbers only in context
        ("do percent", ["2"]),
        ("do din", ["2"]),
        ("saath rupaye", ["60"]),
        ("ek mahina", ["1"]),
        ("do you have time, main aapke saath hoon", []),
        ("aapke saath paanch log", ["5"]),
        ("can you do five thousand today", ["5000"]),
        ("is this one okay", []),
        ("sava", []),
        ("at this point we agree", []),
        # Identifiers are not quantities
        ("4321L", []),
        ("loan LN55102", []),
        ("loan LN-55102", []),
        ("abcde1234f", []),
        ("", []),
        ("haan ji", []),
    ],
)
def test_number_values(text: str, expected: list[str]) -> None:
    assert values(text) == expected


def test_hindi_table_names_each_number_from_0_to_99_once() -> None:
    assert set(HINDI_NUMBERS.values()) == set(range(100))


@pytest.mark.parametrize(
    ("word", "value"),
    # Common spellings written down separately from the table, one per decade pattern.
    [
        ("ikkis", 21),
        ("untis", 29),
        ("paintis", 35),
        ("untalis", 39),
        ("chavalis", 44),
        ("pachpan", 55),
        ("unsath", 59),
        ("painsath", 65),
        ("unhattar", 69),
        ("pachhattar", 75),
        ("unyasi", 79),
        ("pachasi", 85),
        ("navasi", 89),
        ("pachanve", 95),
        ("ninyanve", 99),
    ],
)
def test_irregular_hindi_numbers(word: str, value: int) -> None:
    assert values(word) == [str(value)]


def test_ambiguous_words_are_all_number_words() -> None:
    assert AMBIGUOUS - {"pone"} <= SMALL.keys()


def test_token_spans_match_the_numeric_text() -> None:
    result = normalize("EMI barah hazaar hai aur fee Rs 1,500 hai")

    assert result.numeric.text == "emi 12000 hai aur fee rs 1500 hai"
    assert [result.numeric.text[t.start : t.end] for t in result.numbers] == ["12000", "1500"]


_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "- - twenty thirty forty fifty sixty seventy eighty ninety".split()


def write_english(n: int) -> str:
    """Write a number in Indian English words. Test-only, independent of the parser."""
    for size, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = f" {write_english(n % size)}" if n % size else ""
            return f"{write_english(n // size)} {name}{rest}"
    if n >= 20:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    return _ONES[n]


@given(st.integers(min_value=0, max_value=999_999_999 - 1))
def test_english_words_round_trip(n: int) -> None:
    if n >= 10**9:
        return
    assert values(f"amount {write_english(n)} rupees") == [str(n)]


def group_indian(n: int) -> str:
    """Write digits with Indian grouping. Test-only."""
    head, tail = str(n)[:-3], str(n)[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*parts, tail])


@given(st.integers(min_value=0, max_value=10**11))
def test_both_groupings_round_trip(n: int) -> None:
    assert values(f"rs {group_indian(n)}") == [str(n)]
    assert values(f"rs {n:,}") == [str(n)]


@given(st.text(alphabet="0123456789,. abdeknoprstuy-", max_size=40))
def test_find_numbers_never_overlaps_or_fails(text: str) -> None:
    tokens = find_numbers(text)

    assert all(0 <= t.start < t.end <= len(text) for t in tokens)
    assert all(a.end <= b.start for a, b in pairwise(tokens))
    assert all(isinstance(t.value, Decimal) and t.value.is_finite() for t in tokens)
