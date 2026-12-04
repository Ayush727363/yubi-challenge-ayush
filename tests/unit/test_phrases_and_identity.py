"""Phrase matching with negation, identity checks and account disclosures."""

from datetime import date

import pytest

from callguard.extract.binding import bind_quantities
from callguard.extract.disclosures import find_disclosures
from callguard.extract.identity import IdentityMatch, asks_identity, has_details, match_identity
from callguard.extract.quantities import extract_quantities
from callguard.normalize import normalize
from callguard.policy.models import Phrase
from callguard.policy.phrases import find_phrase

RECORDING = Phrase(
    all_of=(("recorded", "recording", "record kar*"), ("call", "line")), within_words=5
)
UNPAID = Phrase(all_of=(("emi", "loan"), ("nahi bhar*", "pending")), within_words=5)


@pytest.mark.parametrize(
    ("phrase", "text", "found"),
    [
        (RECORDING, "this call is recorded", "call is recorded"),
        (RECORDING, "you are on a recorded line", "recorded line"),
        (RECORDING, "hum call ko record karte hain", "call ko record karte"),
        (RECORDING, "this call is not recorded", None),
        (RECORDING, "this call isn't being recorded", None),
        (RECORDING, "call recording nahi ho rahi", None),
        (RECORDING, "recording nahi, call recorded hai", "call recorded"),
        (RECORDING, "call me when the second payment has been recorded", None),
        (RECORDING, "recorded", None),
        (RECORDING, "calls recorded", None),  # terms match whole words unless they end in *
        (UNPAID, "emi nahi bhari", "emi nahi bhari"),  # the negator is part of the phrase
        (UNPAID, "emi pending nahi hai", None),
        (UNPAID, "", None),
    ],
)
def test_phrases(phrase: Phrase, text: str, found: str | None) -> None:
    span = find_phrase(text, phrase)

    assert (span and text[slice(*span)]) == found


def test_one_word_cannot_serve_two_groups() -> None:
    phrase = Phrase(all_of=(("nodal officer",), ("officer",)))

    assert find_phrase("our nodal officer", phrase) is None
    assert find_phrase("our nodal officer or any officer", phrase)


DETAILS = {"dob": "1994-03-17", "phone_last4": "4821"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("17 march 1994", IdentityMatch.MATCH),
        ("17/03/1994", IdentityMatch.MATCH),
        ("seventeenth march ninety four", IdentityMatch.MATCH),
        ("satrah march unnis sau chauranve", IdentityMatch.MATCH),
        ("17th of March", IdentityMatch.MATCH),
        ("march ki satrah", IdentityMatch.MATCH),
        ("one seven zero three one nine nine four", IdentityMatch.MATCH),
        ("17 3 94", IdentityMatch.MATCH),
        ("4821", IdentityMatch.MATCH),
        ("forty eight twenty one", IdentityMatch.MATCH),
        ("char aath do ek", IdentityMatch.MATCH),
        ("mera number 98765 44821 hai", IdentityMatch.MATCH),
        ("17 march 1995", IdentityMatch.MISMATCH),
        ("17 april 1994", IdentityMatch.MISMATCH),
        ("17 march ninety five", IdentityMatch.MISMATCH),
        ("4812", IdentityMatch.MISMATCH),
        ("haan main Rohan hi hoon", IdentityMatch.ABSENT),
        ("kal", IdentityMatch.ABSENT),
        ("17 tareekh", IdentityMatch.ABSENT),
        ("", IdentityMatch.ABSENT),
    ],
)
def test_identity(text: str, expected: IdentityMatch) -> None:
    assert match_identity(normalize(text), DETAILS) is expected


def test_identity_without_usable_details() -> None:
    assert has_details(DETAILS)
    for details in (None, {}, {"dob": None}, {"dob": "unknown"}, {"phone_last4": "21"}):
        assert not has_details(details)
        assert match_identity(normalize("4821, 17 march 1994"), details) is IdentityMatch.ABSENT


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("apni date of birth bataiye", True),
        ("last four digits of your mobile?", True),
        ("aakhri chaar ank bataiye", True),
        ("aap kaise hain", False),
    ],
)
def test_identity_question(text: str, expected: bool) -> None:
    assert asks_identity(normalize(text)) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("your EMI is 12,499", [{"emi"}]),
        ("due date 10 december hai", [{"due_date"}]),
        ("loan number LN 55102", [{"loan_id"}]),
        ("loan account number 778812", [{"loan_id"}]),
        ("EMI 12499 outstanding", [{"emi", "outstanding"}]),
        ("10 tareekh tak pay kar dijiye", []),
        ("EMI starts from 999", []),
        ("loan number ending 5102", []),
        ("ticket number 778812", []),
        ("aap kaise hain", []),
    ],
)
def test_disclosures(text: str, expected: list[set[str]]) -> None:
    normalized = normalize(text)
    quantities = extract_quantities(normalized, date(2026, 12, 4))
    found = find_disclosures(normalized, bind_quantities(normalized, quantities), "LN-55102")

    assert [{kind.value for kind in d.kinds} for d in found] == expected
