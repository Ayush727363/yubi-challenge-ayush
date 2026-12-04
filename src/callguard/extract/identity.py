"""Checks whether a customer's words match the record's date of birth or phone digits."""

import re
from collections.abc import Iterator, Mapping
from datetime import date
from enum import StrEnum, auto

from callguard.extract.pii import digit_streams
from callguard.normalize import NormalizedText, normalize
from callguard.normalize.dates import find_dates


class IdentityMatch(StrEnum):
    """Result of comparing an utterance with the verification details on record."""

    MATCH = auto()
    MISMATCH = auto()  # a date or digits were given, but not the right ones
    ABSENT = auto()


# The agent asking for a detail that proves identity.
_IDENTITY_QUESTION = re.compile(
    r"\b(?:date of birth|dob|birth\s?date|birthday|janam\s?(?:tithi|tareekh|din)"
    r"|janm\s?(?:tithi|din)|paida\s+kab|last\s+(?:4|four)|(?:aakhri|akhri|antim)\s+(?:4|char|chaar)"
    r"|registered\s+(?:mobile|phone|number)|verify|verification)\b"
)
_YEAR_AFTER = re.compile(r"\s*,?\s*(?:san\s+)?(?:(?:19|20)\s?(\d\d)|'?(\d\d))(?!\s?\d)")


def asks_identity(text: NormalizedText) -> bool:
    """Return whether an agent turn asks the customer to prove their identity."""
    return bool(_IDENTITY_QUESTION.search(text.numeric.text))


def has_details(verification: Mapping[str, str | None] | None) -> bool:
    """Return whether the record holds anything an answer could be compared with."""
    return _birth_date(verification) is not None or bool(_last_four(verification))


def match_identity(
    text: NormalizedText, verification: Mapping[str, str | None] | None
) -> IdentityMatch:
    """Compare the dates and digits of a customer turn with the record.

    A date of birth may be written, spoken in English or Hindi, or given as digits. A missing year
    is accepted, a wrong one is not. Of a longer number, the last four digits are compared.
    """
    results = set(_match_dates(text, _birth_date(verification)))
    results |= set(_match_digits(text, _birth_date(verification), _last_four(verification)))
    if IdentityMatch.MATCH in results:
        return IdentityMatch.MATCH
    return IdentityMatch.MISMATCH if results else IdentityMatch.ABSENT


def _birth_date(verification: Mapping[str, str | None] | None) -> date | None:
    for key, value in (verification or {}).items():
        if value and ("dob" in key.lower() or "birth" in key.lower()):
            mentions = find_dates(normalize(value).numeric.text, None)
            return mentions[0].value if mentions else None
    return None


def _last_four(verification: Mapping[str, str | None] | None) -> tuple[str, ...]:
    """Return the last four digits of every numeric detail except the date of birth."""
    details = []
    for key, value in (verification or {}).items():
        digits = re.sub(r"\D", "", value or "")
        if len(digits) >= 4 and "dob" not in key.lower() and "birth" not in key.lower():
            details.append(digits[-4:])
    return tuple(details)


def _match_dates(text: NormalizedText, birth: date | None) -> Iterator[IdentityMatch]:
    if birth is None:
        return
    numeric = text.numeric.text
    # Resolving against the birth date makes "17 march" without a year land on the right one.
    for mention in find_dates(numeric, birth):
        written = numeric[mention.start : mention.end]
        if mention.alternatives or not re.search(r"\d", written):
            continue  # "kal" or "17 tareekh" is not a date of birth
        year = _YEAR_AFTER.match(numeric, mention.end)
        wrong_year = year and (year[1] or year[2]) != f"{birth.year % 100:02}"
        yield (
            IdentityMatch.MATCH
            if mention.value == birth and not wrong_year
            else IdentityMatch.MISMATCH
        )


def _match_digits(
    text: NormalizedText, birth: date | None, last_four: tuple[str, ...]
) -> Iterator[IdentityMatch]:
    expected = set(last_four)
    if birth:
        day, month, year = birth.day, birth.month, birth.year
        for written in (f"{day:02}{month:02}", f"{day}{month}"):
            expected |= {f"{written}{year}", f"{written}{year % 100:02}"}
        expected.add(f"{year}{month:02}{day:02}")
    if not expected:
        return
    for stream in digit_streams(text):
        digits = "".join(chunk.digits for chunk in stream)
        if digits in expected or (len(digits) >= 10 and digits[-4:] in last_four):
            yield IdentityMatch.MATCH
        elif len(digits) in (4, 6, 8):
            yield IdentityMatch.MISMATCH
    for token in text.numbers:  # "four thousand eight hundred twenty one"
        if token.value >= 1000 and f"{token.value.normalize():f}" in last_four:
            yield IdentityMatch.MATCH
