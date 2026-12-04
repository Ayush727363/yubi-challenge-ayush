"""ASR joins, percent words, dates and clock times."""

from datetime import date, time
from itertools import pairwise

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.normalize import normalize
from callguard.normalize.dates import find_dates, find_times

CALL_DATE = date(2026, 12, 4)  # a Friday


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A B C D E 1 2 3 4 F", "abcde1234f"),
        ("a b c p e one two three four f", "abcpe1234f"),
        ("A B C D E 1234 F", "abcde1234f"),
        ("A-B-C-D-E 1 2 3 4 F", "abcde1234f"),
        ("H D F C 0 0 0 1 2 3 4", "hdfc0001234"),
        ("p for papa a for apple n for nancy", "pan"),
        ("E M I 1 2 4 9 9 hai", "emi 12499 hai"),
        ("E.M.I. 12499", "emi. 12499"),
        ("o t p", "otp"),
        ("double five", "55"),
        ("triple seven", "777"),
        ("nine eight double five triple seven one zero two", "9855777102"),
        ("nau aath saat chhe", "9876"),
        ("char aath do ek", "4821"),
        ("last four digits 4 8 2 1", "last 4 digits 4821"),
        ("ninety eight seven six five four", "98 7654"),
        ("two nine five hundred", "2 9 500"),
        ("double the amount", "double the amount"),
        ("do teen din", "2 3 din"),
        ("plan a ya b", "plan a ya b"),
        ("14 per cent", "14 %"),
        ("chaudah pratishat", "14 %"),
        ("saade chaudah taka", "14.5 %"),
    ],
)
def test_numeric_view(text: str, expected: str) -> None:
    assert normalize(text).numeric.text == expected


def test_span_of_a_spoken_rate_is_the_exact_source_text() -> None:
    original = "Aapka rate, umm, saade  chaudah pratishat hai"
    numeric = normalize(original).numeric

    assert numeric.text == "aapka rate, 14.5 % hai"
    start, end = numeric.to_original(12, 18)
    assert (start, end) == (17, 41)
    assert original[start:end] == "saade  chaudah pratishat"


def test_span_of_a_spelled_identifier_is_the_exact_source_text() -> None:
    original = "PAN hai A B C P E, uh, 1 2 3 4 F ji"
    numeric = normalize("PAN hai A B C P E 1 2 3 4 F ji").numeric
    start = numeric.text.index("abcpe1234f")

    assert numeric.to_original(start, start + 10) == (8, 27)
    assert "1234" in normalize(original).numeric.text


def dates(text: str, call_date: date | None = CALL_DATE) -> list[tuple[str, list[str]]]:
    """Return (value, alternatives) of each date in a raw utterance, in ISO form."""
    return [
        (m.value.isoformat() if m.value else "?", [d.isoformat() for d in m.alternatives])
        for m in find_dates(normalize(text).numeric.text, call_date)
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("aaj", [("2026-12-04", [])]),
        ("kal", [("2026-12-05", ["2026-12-03"])]),
        ("parso", [("2026-12-06", ["2026-12-02"])]),
        ("tomorrow", [("2026-12-05", [])]),
        ("yesterday", [("2026-12-03", [])]),
        ("day after tomorrow", [("2026-12-06", [])]),
        ("10 tareekh", [("2026-12-10", ["2026-11-10"])]),
        ("das tareekh tak", [("2026-12-10", ["2026-11-10"])]),
        ("2 tareekh", [("2027-01-02", ["2026-12-02"])]),
        ("4 tareekh", [("2026-12-04", ["2026-11-04"])]),
        ("31 tareekh", [("2026-12-31", ["2026-10-31"])]),
        ("agle mahine ki 10 tareekh", [("2027-01-10", [])]),
        ("pichle mahine ki 10 tareekh", [("2026-11-10", [])]),
        ("10th December", [("2026-12-10", [])]),
        ("December 10", [("2026-12-10", [])]),
        ("tenth of december", [("2026-12-10", [])]),
        ("twenty first december", [("2026-12-21", [])]),
        ("5 january", [("2027-01-05", [])]),
        ("28 november", [("2026-11-28", [])]),
        ("10 December 2027", [("2027-12-10", [])]),
        ("17 march 1994", [("1994-03-17", [])]),
        ("satrah march unnis sau chauranve", [("1994-03-17", [])]),
        ("10/12", [("2026-12-10", [])]),
        ("10/12/2026", [("2026-12-10", [])]),
        ("10-12-26 nahi, 10/12/26", [("2026-12-10", [])]),
        ("10.12.2026", [("2026-12-10", [])]),
        ("2026-12-10", [("2026-12-10", [])]),
        ("by the 10th", [("2026-12-10", ["2026-11-10"])]),
        ("10th ko", [("2026-12-10", ["2026-11-10"])]),
        # Not dates
        ("25/13", []),
        ("31/11", []),
        ("we are open 24/7", []),
        ("5th EMI", []),
        ("you may 10 times", []),
        ("2-3 din", []),
        ("40 tareekh", []),
        ("aajkal", []),
        ("", []),
    ],
)
def test_dates(text: str, expected: list[tuple[str, list[str]]]) -> None:
    assert dates(text) == expected


def test_day_31_skips_a_short_month() -> None:
    assert dates("31 tareekh", date(2026, 11, 5)) == [("2026-12-31", ["2026-10-31"])]


@pytest.mark.parametrize("text", ["kal", "10 tareekh", "10 december", "10/12"])
def test_date_without_a_call_date_is_unresolved(text: str) -> None:
    assert dates(text, None) == [("?", [])]


@given(
    st.text(alphabet="0123456789/-. dectarkhmyjnpo", max_size=40),
    st.one_of(st.none(), st.dates()),
)
def test_find_dates_never_fails(text: str, call_date: date | None) -> None:
    mentions = find_dates(text, call_date)

    assert all(a.end <= b.start for a, b in pairwise(mentions))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("shaam 6 baje", [time(18)]),
        ("shaam ko chhe baje", [time(18)]),
        ("saade chhe baje", [time(18, 30)]),
        ("sava paanch baje", [time(17, 15)]),
        ("paune paanch baje", [time(16, 45)]),
        ("subah 9 baje", [time(9)]),
        ("10 baje", [time(10)]),
        ("raat 9 baje", [time(21)]),
        ("5 pm", [time(17)]),
        ("5:30 p.m.", [time(17, 30)]),
        ("12 am", [time(0)]),
        ("17:30", [time(17, 30)]),
        ("6 o'clock in the evening", [time(18)]),
        ("25 baje", []),
        ("6 days", []),
        ("12499", []),
    ],
)
def test_times(text: str, expected: list[time]) -> None:
    assert [m.value for m in find_times(normalize(text).numeric.text)] == expected
