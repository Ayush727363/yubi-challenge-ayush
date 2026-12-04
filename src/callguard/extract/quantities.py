"""Percent, money, date and count mentions with spans and hedge flags.

A bare number ("EMI 12499 hai") is a ``NUMBER``: it may turn out to be money or a rate, but only a
cue word can say so (see ``binding``). Counts ("24 months") and identifiers never bind to a field.
"""

import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum, auto
from itertools import pairwise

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
    readings of an ambiguous date. ``hedged`` means "about"; ``generic`` means "from", "up to", a
    quote for another product or a figure that would apply later; ``negated`` means "not 8%";
    ``past`` means an earlier figure.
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
    negated: bool = False
    past: bool = False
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
    r"\bfrom[\s.]*(?:₹|rs\.?|inr)?\s*$"
    r"|\b(?:start(?:s|ing)?(?:\s+(?:from|at))?|as low as|up\s?to|maximum|minimum|generally|usually"
    r"|typically|normally|aam taur par)(?:\s+\w+)?[\s.]*(?:₹|rs\.?|inr)?\s*$"
)
_GENERIC_AFTER = re.compile(
    r"\s*(?:tak\b|onwards?\b|se (?:shuru|shuruaat|start|chalu|lekar|le kar)\b)"
)
_GENERIC_CLAUSE = re.compile(
    r"\b(?:new customers?|naye (?:customers?|grahak(?:on)?)|market|in general)\b"
)

# A quote for another product is not a claim about this account. It lasts until the sentence ends or
# the speaker returns to the existing loan. "Aapka naya EMI" (a revised EMI) is still a claim.
_NEW_PRODUCT = re.compile(
    r"\b(?:(?:new|naya|naye|nayi|fresh|another|additional|dusra|doosra|second)\s+(?:\w+\s+)?"
    r"(?:loan|offer|scheme|plan|card|product)|top\s?up|pre\s?-?approved|balance transfer"
    r"|eligible|offer(?:ing)? (?:you|aapko)|aapko offer)\b"
)
_NEW_PRODUCT_END = re.compile(
    r"(?<!\brs)[.?!](?=\s|$)"
    r"|\b(?:current|existing|maujooda|puran[aei]|running|chalu"
    r"|abhi (?:ka|ki|wala|wali))\b"
)

# "8% nahi hai, 14% hai" denies the first figure; "12499 nahi bhari" (not paid) does not.
_NEGATED_AFTER = re.compile(
    r"\s*(?:hi\s+)?nahin?\b(?=\s*(?:(?:hai|hain|tha|thi|balki)\b|[,.;]|₹|rs\b|\d|$))"
)
_NEGATED_BEFORE = re.compile(r"\b(?:not|isn'?t|wasn'?t)\s*$")
_PAST_AFTER = re.compile(r"\s*(?:(?:hua|hoti|hota)\s+)?(?:tha|thi)\b")
_PAST_BEFORE = re.compile(
    r"\b(?:pehle|pahle|earlier|previously|used to be|last (?:month|year)"
    r"|pichl[eai] (?:mahin[ae]|saal))"
    r"(?:\s+(?!(?:is|are|hai|hain|now|ab)\b)\w+){0,4}\s*$"
)

# What a figure would become is not what it is. Plain "hogi" stays a claim: it is a polite "is".
_FUTURE_AFTER = re.compile(r"\s*(?:(?:rupees|rupaye|%|rs)\s*)?ho (?:jayeg|jaeg|jaayeg|sakt)[aie]\b")
_FUTURE_BEFORE = re.compile(
    r"\b(?:would be|could be|will (?:become|be reduced to|come down to|drop to|go up to)"
    r"|reduced? (?:it )?to)(?:\s+\w+)?\s*$"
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
    r"|\b(?:and|aur|or|ya|but|lekin|magar|while|whereas|jabki|tatha|evam|to|toh|then|if|agar|jo"
    r"|warna|varna|otherwise|because|kyunki|kyonki)\b"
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
    spans = [(m.start, m.end) for m in dates]
    spans += [(m.start, m.end) for m in find_times(numeric)]
    spans += [m.span() for m in _SLASHED.finditer(numeric)]
    taken = bytearray(len(numeric))
    for start, end in spans:
        taken[start:end] = b"\x01" * (end - start)
    general = _general_clauses(numeric)
    quantities = [_from_date(text, mention) for mention in dates]
    previous: Quantity | None = None
    for token in text.numbers:
        if any(taken[token.start : token.end]):
            continue
        quantity = _from_number(text, token, in_general=bool(general[token.start]))
        if previous and _continues_identifier(numeric, previous, quantity):
            quantity = replace(quantity, kind=QuantityKind.IDENTIFIER)
        quantities.append(quantity)
        previous = quantity
    return tuple(sorted(quantities, key=lambda q: q.numeric_start))


def _general_clauses(numeric: str) -> bytearray:
    """Mark the characters that talk about the market, new customers or another product."""
    marks = bytearray(len(numeric))
    if _GENERIC_CLAUSE.search(numeric):
        edges = [0, *clause_boundaries(numeric), len(numeric)]
        for start, end in pairwise(edges):
            if _GENERIC_CLAUSE.search(numeric, start, end):
                marks[start:end] = b"\x01" * (end - start)
    for product in _NEW_PRODUCT.finditer(numeric):
        finish = _NEW_PRODUCT_END.search(numeric, product.end())
        end = finish.start() if finish else len(numeric)
        marks[product.start() : end] = b"\x01" * (end - product.start())
    return marks


def _continues_identifier(numeric: str, previous: Quantity, quantity: Quantity) -> bool:
    """Return whether a number is the next group of digits of "account number 5521 0098"."""
    return (
        previous.kind is QuantityKind.IDENTIFIER
        and quantity.kind is QuantityKind.NUMBER
        and not numeric[previous.numeric_end : quantity.numeric_start].strip(" -")
    )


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


def _from_number(text: NormalizedText, token: NumberToken, *, in_general: bool) -> Quantity:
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
        generic=in_general
        or bool(_GENERIC_BEFORE.search(before) or _GENERIC_AFTER.match(numeric, end))
        or bool(_FUTURE_BEFORE.search(before) or _FUTURE_AFTER.match(numeric, end)),
        negated=bool(_NEGATED_AFTER.match(numeric, end) or _NEGATED_BEFORE.search(before)),
        past=bool(_PAST_AFTER.match(numeric, end) or _PAST_BEFORE.search(before)),
        period=period,
    )


def _period(before: str, numeric: str, end: int) -> Period | None:
    for period in Period:
        if _PERIOD[period].match(numeric, end) or _PERIOD_BEFORE[period].search(before):
            return period
    return None
