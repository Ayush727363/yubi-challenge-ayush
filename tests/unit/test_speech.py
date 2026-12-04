"""How the generator writes numbers, checked against values written by hand, not by our parser."""

# ruff: noqa: S311 - a seeded generator is what makes the calls reproducible

from datetime import date
from random import Random

import pytest

from callguard.generator.records import make_identifier
from callguard.generator.speech import (
    grouped,
    in_english,
    in_hindi,
    luhn,
    say_birth_date,
    say_date,
    say_rate,
    verhoeff,
)


@pytest.mark.parametrize(
    ("number", "english", "hindi", "digits"),
    [
        (0, "zero", "shunya", "0"),
        (450, "four hundred fifty", "chaar sau pachas", "450"),
        (12_450, "twelve thousand four hundred fifty", "barah hazaar chaar sau pachas", "12,450"),
        (7_00_000, "seven lakh", "saat lakh", "7,00,000"),
        (1_23_45_699, "one crore twenty three lakh forty five thousand six hundred ninety nine",
         "ek crore teis lakh paintalis hazaar chhe sau ninyanve", "1,23,45,699"),
    ],
)  # fmt: skip
def test_amounts(number: int, english: str, hindi: str, digits: str) -> None:
    assert (in_english(number), in_hindi(number), grouped(number)) == (english, hindi, digits)


def all_ways(say: object, *args: object, **options: object) -> set[str]:
    return {say(*args, Random(i), **options) for i in range(200)}  # type: ignore[operator]


def test_rates() -> None:
    assert {"8.75%", "8.75 percent", "eight point seven five percent"} <= all_ways(
        say_rate, 8.75, "en"
    )
    hindi = all_ways(say_rate, 8.75, "hi")
    assert {"paune nau pratishat", "8.75 pratishat"} <= hindi
    assert "saade dus percent" not in hindi
    assert "saade das percent" in all_ways(say_rate, 10.5, "hi")
    assert "sava gyarah percent" in all_ways(say_rate, 11.25, "hi")


def test_dates() -> None:
    day = date(2026, 12, 21)
    assert all_ways(say_date, day, "en") == {
        *("21 December", "21st December", "December 21", "the twenty first of December", "21/12"),
    }
    assert "21 tareekh" not in all_ways(say_date, day, "hi")
    assert {"21 tareekh", "ikkis tareekh"} <= all_ways(say_date, day, "hi", near=True)
    assert {"9 April 1988", "09/04/1988", "ninth April nineteen eighty eight"} <= all_ways(
        say_birth_date, date(1988, 4, 9), "en"
    )


def test_check_digits() -> None:
    # Published examples: a textbook Verhoeff number and a card network's test card.
    assert verhoeff("2363")
    assert not verhoeff("2364")
    assert luhn("4111111111111111")
    assert not luhn("4111111111111112")


def test_identifiers_are_not_those_of_real_people() -> None:
    for i in range(50):
        random = Random(i)
        aadhaar, card = make_identifier("Aadhaar", random), make_identifier("card", random)
        assert len(aadhaar) == 12 and aadhaar.startswith("9999") and verhoeff(aadhaar)
        assert len(card) == 16 and card.startswith("411111") and luhn(card)
