"""Absolute and relative dates resolved against the call date, and clock times.

Works on the numeric view, where number words are already digits ("das tareekh" is "10 tareekh").
Some expressions are ambiguous: "kal" is tomorrow or yesterday. ``value`` holds the default reading
from SPEC section 6 and ``alternatives`` the others.
"""

import calendar
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, time, timedelta

from callguard.normalize.numbers import MONTHS

_MONTH_NUMBERS = {name.lower(): n for n, name in enumerate(calendar.month_abbr) if name}

_ORDINALS = {
    word: value
    for value, word in enumerate(
        "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
        "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth "
        "twentieth".split(),
        start=1,
    )
} | {"thirtieth": 30}
_DAY = (
    r"(?<![\d.,/])(?<!\d-)(?P<day>\d{1,2}(?:st|nd|rd|th)?"
    rf"|(?:[23]0[\s-])?(?:{'|'.join(_ORDINALS)}))(?!\d)"
)
_YEAR = r"(?:,?\s+(?P<year>(?:19|20)\d\d)\b)?"
_TAREEKH = r"(?:tareekh|tarikh|taarikh|tareek)\b"

_ISO = re.compile(r"(?<![\d-])(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})(?![\d-])")
_NUMERIC = re.compile(
    r"(?<![\d./-])(?P<day>\d{1,2})(?:/(?P<month>\d{1,2})(?:/(?P<year>\d{4}|\d{2}))?"
    r"|(?P<sep>[-.])(?P<month2>\d{1,2})(?P=sep)(?P<year2>\d{4}))(?![\d/]|\.\d)"
)
_DAY_MONTH = re.compile(rf"{_DAY}\s*(?:of\s+)?(?P<month>{MONTHS})\b{_YEAR}")
_MONTH_DAY = re.compile(rf"\b(?P<month>{MONTHS})\s+(?:the\s+|ki\s+)?{_DAY}{_YEAR}")
_DAY_OF_MONTH = re.compile(
    rf"(?:\b(?P<which>agle|next|pichle|last)\s+(?:mahine|month)\s+(?:ki\s+|ke\s+)?)?{_DAY}\s*"
    rf"{_TAREEKH}"
)
_BARE_ORDINAL = re.compile(
    r"\b(?:on|by|before|till|until)\s+(?:the\s+)?(?P<day>\d{1,2})(?:st|nd|rd|th)\b"
    r"|(?<!\d)(?P<day2>\d{1,2})(?:st|nd|rd|th)(?=\s+(?:ko|tak|se)\b)"
)
_RELATIVE = re.compile(
    r"\b(?:day after tomorrow|day before yesterday|tomorrow|yesterday|today|aaj|kal|parso|parson)\b"
)
_RELATIVE_DAYS = {
    "aaj": (0,),
    "today": (0,),
    "tomorrow": (1,),
    "yesterday": (-1,),
    "day after tomorrow": (2,),
    "day before yesterday": (-2,),
    "kal": (1, -1),
    "parso": (2, -2),
    "parson": (2, -2),
}
# "you may 10 ..." is a verb; "10 may be" is too.
_MAY_VERB = re.compile(r"\b(?:i|you|we|they|he|she|it|aap)\s+may\b|\bmay\s+(?:be|not|i|we|have)\b")
_IDIOMS = {"24/7"}

_CLOCK = re.compile(
    r"(?:\b(?P<part>subah|morning|dopahar|dopaher|shaam|sham|evening|raat|night)\s+"
    r"(?:ko\s+|ke\s+|mein\s+)?)?"
    r"(?<![\d.:])(?P<hour>\d{1,2})(?:(?P<sep>[:.])(?P<minute>\d{1,2}))?"
    r"(?:\s*(?P<unit>am|pm|a\.m\.?|p\.m\.?|baje|bje|o'clock)\b"
    r"(?:\s+in\s+the\s+(?P<part2>morning|afternoon|evening))?)?(?![\d:])"
)
_EVENING = {"shaam", "sham", "evening", "dopahar", "dopaher", "afternoon"}
_QUARTERS = {"5": 30, "25": 15, "75": 45}  # "saade chhe baje" is 6.5 in the numeric view


@dataclass(frozen=True, slots=True)
class DateMention:
    """A date and its span. ``value`` is None when it needs a call date that is missing.

    ``names_month`` is False for "kal" or "10 tareekh", which say nothing without a call date.
    """

    start: int
    end: int
    value: date | None
    alternatives: tuple[date, ...] = ()
    names_month: bool = True


@dataclass(frozen=True, slots=True)
class TimeMention:
    """A clock time and its span."""

    start: int
    end: int
    value: time


def find_dates(text: str, call_date: date | None) -> list[DateMention]:
    """Find dates in the numeric view, left to right, without overlap. Invalid dates are skipped."""
    mentions: list[DateMention] = []
    taken = bytearray(len(text))
    for mention in _candidates(text, call_date):
        if not any(taken[mention.start : mention.end]):
            taken[mention.start : mention.end] = b"\x01" * (mention.end - mention.start)
            mentions.append(mention)
    return sorted(mentions, key=lambda m: m.start)


def _candidates(text: str, call_date: date | None) -> Iterator[DateMention]:
    """Yield possible dates, most specific pattern first."""
    for match in _ISO.finditer(text):
        yield from _full(match, int(match["year"]), int(match["month"]), int(match["day"]))
    for match in _NUMERIC.finditer(text):
        if match.group() in _IDIOMS:
            continue
        month = int(match["month"] or match["month2"])
        year = match["year"] or match["year2"]
        yield from _day_and_month(match, int(match["day"]), month, year, call_date)
    for pattern in (_DAY_MONTH, _MONTH_DAY):
        for match in pattern.finditer(text):
            if match["month"] == "may" and _MAY_VERB.search(
                text, max(0, match.start() - 6), match.end() + 6
            ):
                continue
            month = _MONTH_NUMBERS[match["month"][:3]]
            yield from _day_and_month(match, _day(match["day"]), month, match["year"], call_date)
    for match in _DAY_OF_MONTH.finditer(text):
        yield from _day_only(match, _day(match["day"]), match["which"], call_date)
    for match in _BARE_ORDINAL.finditer(text):
        yield from _day_only(match, int(match["day"] or match["day2"]), None, call_date)
    for match in _RELATIVE.finditer(text):
        days = _RELATIVE_DAYS[match.group()]
        values = [_shift(call_date, d) for d in days] if call_date else [None]
        others = tuple(v for v in values[1:] if v is not None)
        yield DateMention(match.start(), match.end(), values[0], others, names_month=False)


def _day(written: str) -> int:
    """Read "10", "10th", "tenth" or "20 first" as a day of the month."""
    digits = re.match(r"\d+", written)
    word = written.split()[-1].split("-")[-1]
    return (int(digits.group()) if digits else 0) + _ORDINALS.get(word, 0)


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _shift(start: date, days: int) -> date | None:
    try:
        return start + timedelta(days=days)
    except OverflowError:
        return None


def _full(match: re.Match[str], year: int, month: int, day: int) -> Iterator[DateMention]:
    value = _make(year, month, day)
    if value:
        yield DateMention(match.start(), match.end(), value)


def _day_and_month(
    match: re.Match[str], day: int, month: int, year: str | None, call_date: date | None
) -> Iterator[DateMention]:
    """Resolve a day and month; without a year, take the occurrence nearest to the call."""
    if year:
        yield from _full(match, int(year) + (2000 if len(year) == 2 else 0), month, day)
    elif _make(2000, month, day) is None:  # 2000 is a leap year, so 29 February is allowed
        return
    elif call_date is None:
        yield DateMention(match.start(), match.end(), None)
    else:
        near = range(call_date.year - 4, call_date.year + 5)
        options = [d for d in (_make(y, month, day) for y in near if 0 < y < 10000) if d]
        if options:
            value = min(options, key=lambda d: (abs((d - call_date).days), d))
            yield DateMention(match.start(), match.end(), value)


def _day_only(
    match: re.Match[str], day: int, which: str | None, call_date: date | None
) -> Iterator[DateMention]:
    """Resolve "10 tareekh" to the next such day; the previous one is the alternative."""
    if not 1 <= day <= 31:
        return
    if call_date is None:
        yield DateMention(match.start(), match.end(), None, names_month=False)
        return
    months = [(m // 12, m % 12 + 1) for m in _month_range(call_date)]
    dates = [_make(y, m, day) for y, m in months if 0 < y < 10000]
    this_month = (call_date.year, call_date.month)
    if which:
        wanted = 1 if which in ("agle", "next") else -1
        year, month = months[months.index(this_month) + wanted]
        value = _make(year, month, day) if 0 < year < 10000 else None
        if value:
            yield DateMention(match.start(), match.end(), value, names_month=False)
        return
    coming = [d for d in dates if d and d >= call_date]
    past = [d for d in dates if d and d < call_date]
    if coming:
        previous = tuple(past[-1:])
        yield DateMention(match.start(), match.end(), coming[0], previous, names_month=False)


def _month_range(call_date: date) -> range:
    """Return month numbers (year * 12 + month - 1) from three before to three after the call."""
    current = call_date.year * 12 + call_date.month - 1
    return range(current - 3, current + 4)


def find_times(text: str) -> list[TimeMention]:
    """Find clock times in the numeric view: "6 baje", "shaam 6.5 baje", "5 pm", "17:30"."""
    found = []
    for match in _CLOCK.finditer(text):
        has_colon = match["sep"] == ":" and len(match["minute"]) == 2
        if not (match["unit"] or has_colon):
            continue
        value = _clock_value(match)
        if value:
            found.append(TimeMention(match.start(), match.end(), value))
    return found


def _clock_value(match: re.Match[str]) -> time | None:
    hour, minute = int(match["hour"]), match["minute"] or "0"
    unit = (match["unit"] or "").replace(".", "")
    part = match["part"] or match["part2"] or ""
    if match["sep"] == "." and unit in ("baje", "bje"):
        minutes = _QUARTERS.get(minute, int(minute))
    else:
        minutes = int(minute)
    if unit == "pm" or part in _EVENING:
        hour += 12 if hour < 12 else 0
    elif part in ("raat", "night"):
        hour = 0 if hour == 12 else hour + (12 if 6 <= hour < 12 else 0)
    elif unit == "am":
        hour = 0 if hour == 12 else hour
    elif unit and not part and 1 <= hour <= 7:
        hour += 12  # "6 baje" about a call means the evening, not dawn
    return time(hour, minutes) if hour < 24 and minutes < 60 else None
