"""Percent, money, date and count mentions with spans and hedge flags.

A bare number ("EMI 12499 hai") is a ``NUMBER``: it may turn out to be money or a rate, but only a
cue word can say so (see ``binding``). Counts ("24 months") and identifiers never bind to a field.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum, auto

from callguard.normalize import NormalizedText
from callguard.normalize.dates import DateMention, find_dates, find_times
from callguard.normalize.numbers import NumberToken


class QuantityKind(StrEnum):
    """What a quantity measures."""

    PERCENT = auto()
    MONEY = auto()
    DATE = auto()
    COUNT = auto()
    NUMBER = auto()
    IDENTIFIER = auto()


class Period(StrEnum):
    """Period a percentage refers to, when it is said."""

    MONTHLY = auto()
    YEARLY = auto()


@dataclass(frozen=True, slots=True)
class Quantity:
    """One quantity said in a turn.

    ``start``/``end`` index the original text, ``numeric_start``/``numeric_end`` the numeric view.
    ``value`` is None only for a date that needs a missing call date. ``alternatives`` holds other
    readings of an ambiguous date. ``hedged`` means "about"; ``generic`` means "from" or "up to".
    """

    kind: QuantityKind
    value: Decimal | date | None
    start: int
    end: int
    numeric_start: int
    numeric_end: int
    alternatives: tuple[date, ...] = ()
    hedged: bool = False
    generic: bool = False
    period: Period | None = None


_CURRENCY_BEFORE = re.compile(r"(?:₹|\b(?:rs\.?|inr|rupees?))\s*$")
_CURRENCY_AFTER = re.compile(
    r"\s*(?:/-|(?:rupees?|rupaye|rupaiye|rupay|rupaiya|rupiya|rupye|rs|inr)\b)(?:\s*/-)?"
)
_PERCENT_AFTER = re.compile(r"\s*%")
_COUNT_AFTER = re.compile(
    r"(?:st|nd|rd|th)\b|\s*-?\s*(?:more\s+)?(?:days?|din|dino|dinon|weeks?|hafte|hafta|hafton"
    r"|months?|mahine|mahina|mahino|years?|saal|hours?|ghante|ghanta|minutes?|minat|seconds?"
    r"|emis|kishte|kishten|installments|instalments|times|baar|calls|logo?n?|people)\b"
)
_IDENTIFIER_BEFORE = re.compile(
    r"(?:\b(?:number|no|id|otp|pin|cvv|code|reference|ref|ending|digits?)\b|\ba/c\b|#)"
    r"(?:\s+(?:is|hai|in|with|me|mein))?\s*[.:#-]?\s*$"
)
_SLASHED = re.compile(r"\d+/\d+")  # "24/7" and invalid dates are not amounts

_HEDGE_BEFORE = re.compile(
    r"\b(?:around|about|approx(?:imately)?|roughly|nearly|almost|lagbhag|lagbag|kareeb|karib"
    r"|kareeban|takreeban|taqreeban)(?:\s+\w+)?[\s.]*(?:₹|rs\.?|inr)?\s*$"
)
_HEDGE_AFTER = re.compile(r"\s*(?:approx|or so\b|ke (?:aas\s?paas|kareeb|karib)\b)")
_GENERIC_BEFORE = re.compile(
    r"\b(?:start(?:s|ing)?(?:\s+(?:from|at))?|as low as|up\s?to|maximum|minimum|generally|usually"
    r"|typically|normally|aam taur par)(?:\s+\w+)?[\s.]*(?:₹|rs\.?|inr)?\s*$"
)
_GENERIC_AFTER = re.compile(
    r"\s*(?:tak\b|onwards?\b|se (?:shuru|shuruaat|start|chalu|lekar|le kar)\b)"
)
_GENERIC_CLAUSE = re.compile(
    r"\b(?:new customers?|naye (?:customers?|grahak(?:on)?)|market|in general)\b"
)

_PERIOD = {
    Period.MONTHLY: re.compile(
        r"\s*(?:(?:per|a|every|har|prati)\s+(?:month|mahin[ae])|monthly|pm\b|p\.m\.)"
    ),
    Period.YEARLY: re.compile(
        r"\s*(?:(?:per|a|every|har|prati)\s+(?:year|annum|saal)|yearly|annual(?:ly)?|pa\b|p\.a\.)"
    ),
}
_PERIOD_BEFORE = {
    Period.MONTHLY: re.compile(r"\bmonthly(?:\s+\w+){0,3}\s*$"),
    Period.YEARLY: re.compile(r"\b(?:yearly|annual)(?:\s+\w+){0,3}\s*$"),
}

# Where one statement ends and another may begin. Not "rs." and not a comma inside a number.
_CLAUSE_END = re.compile(
    r"(?<!\brs)[.,;:?!](?=\s|$)"
    r"|\b(?:and|aur|or|ya|but|lekin|magar|while|whereas|jabki|tatha|evam)\b"
)
_LOOK_BACK = 48


def clause_boundaries(numeric: str) -> list[int]:
    """Return the positions in the numeric view where clauses end, in order."""
    return [match.start() for match in _CLAUSE_END.finditer(numeric)]


def extract_quantities(text: NormalizedText, call_date: date | None) -> tuple[Quantity, ...]:
    """Return every quantity in an utterance, in order of appearance, without overlap."""
    numeric = text.numeric.text
    if not text.numbers and not numeric:
        return ()
    dates = find_dates(numeric, call_date)
    taken = [(m.start, m.end) for m in dates]
    taken += [(m.start, m.end) for m in find_times(numeric)]
    taken += [m.span() for m in _SLASHED.finditer(numeric)]
    quantities = [_from_date(text, mention) for mention in dates]
    quantities += [
        _from_number(text, token)
        for token in text.numbers
        if all(token.end <= start or token.start >= end for start, end in taken)
    ]
    return tuple(sorted(quantities, key=lambda q: q.numeric_start))


def _from_date(text: NormalizedText, mention: DateMention) -> Quantity:
    start, end = text.numeric.to_original(mention.start, mention.end)
    return Quantity(
        kind=QuantityKind.DATE,
        value=mention.value,
        start=start,
        end=end,
        numeric_start=mention.start,
        numeric_end=mention.end,
        alternatives=mention.alternatives,
    )


def _from_number(text: NormalizedText, token: NumberToken) -> Quantity:
    """Type a number by the units and cues directly around it."""
    numeric = text.numeric.text
    start, end = token.start, token.end
    before = numeric[max(0, start - _LOOK_BACK) : start]
    period = None
    currency = _CURRENCY_BEFORE.search(before)
    if unit := _PERCENT_AFTER.match(numeric, end):
        kind, end = QuantityKind.PERCENT, unit.end()
        period = _period(before, numeric, end)
    elif (unit := _CURRENCY_AFTER.match(numeric, end)) or currency:
        kind = QuantityKind.MONEY
        end = unit.end() if unit else end
        if currency:
            start -= len(before) - currency.start()
            before = before[: currency.start()]
    elif unit := _COUNT_AFTER.match(numeric, end):
        kind, end = QuantityKind.COUNT, unit.end()
    elif _IDENTIFIER_BEFORE.search(before):
        kind = QuantityKind.IDENTIFIER
    else:
        kind = QuantityKind.NUMBER
    original_start, original_end = text.numeric.to_original(start, end)
    return Quantity(
        kind=kind,
        value=token.value,
        start=original_start,
        end=original_end,
        numeric_start=start,
        numeric_end=end,
        hedged=bool(_HEDGE_BEFORE.search(before) or _HEDGE_AFTER.match(numeric, end)),
        generic=_is_generic(numeric, before, start, end),
        period=period,
    )


def _period(before: str, numeric: str, end: int) -> Period | None:
    for period in Period:
        if _PERIOD[period].match(numeric, end) or _PERIOD_BEFORE[period].search(before):
            return period
    return None


def _is_generic(numeric: str, before: str, start: int, end: int) -> bool:
    """Return whether a figure is advertised in general rather than stated for this account."""
    if _GENERIC_BEFORE.search(before) or _GENERIC_AFTER.match(numeric, end):
        return True
    boundaries = clause_boundaries(numeric)
    clause_start = max((b for b in boundaries if b < start), default=0)
    clause_end = min((b for b in boundaries if b >= end), default=len(numeric))
    return bool(_GENERIC_CLAUSE.search(numeric, clause_start, clause_end))
