"""English and Hinglish number words to numeric values; Indian digit grouping.

One grammar reads digits, English words and romanized Hindi words, alone or mixed ("12 thousand
499", "do lakh 45 hazaar"). Only well-formed numbers are combined: "nine eight" stays two numbers.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum, StrEnum, auto

from callguard.normalize.number_words import (
    AMBIGUOUS,
    ATTACHED_SCALES,
    ENGLISH_TENS,
    ENGLISH_UNITS,
    FIXED,
    HINDI_NUMBERS,
    HUNDRED,
    MODIFIERS,
    SCALES,
    SMALL,
    TOGETHER,
    TOGETHER_AFTER,
)
from callguard.normalize.spans import Edit, MappedText

MONTHS = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DAY_OR_CLOCK = rf"(?:tareekh|tarikh|taarikh|tareek|baje|bje|{MONTHS})\b"
_COUNT_UNITS = (
    r"(?:days?|din|dino|dinon|weeks?|hafte|hafta|hafton|months?|mahine|mahina|mahino|years?|saal"
    r"|hours?|ghante|ghanta|minutes?|minat|emis?|kisht|kishte|kishten|installments?|instalments?)\b"
)
_CURRENCY_AFTER = r"(?:rs|inr|rupees?|rupaye|rupaiye|rupay|rupaiya|rupiya|rupye)\b"

_AFTER_SCALE = re.compile(rf"\s*(?:%|{_DAY_OR_CLOCK}|{_COUNT_UNITS})")
_AFTER_HUNDRED = re.compile(rf"\s*{_DAY_OR_CLOCK}")
_UNIT_AFTER = re.compile(rf"\s*(?:%|/-|{_DAY_OR_CLOCK}|{_COUNT_UNITS}|{_CURRENCY_AFTER})")
_CURRENCY_WORD = re.compile(rf"\s*{_CURRENCY_AFTER}")
_CURRENCY_BEFORE = re.compile(r"(?:₹|\b(?:rs\.?|inr|rupees?))\s*$")

# Indian (2,45,000) or Western (245,000) grouping; "2,4,5" is three numbers.
_GROUPED = r"(?<!\d,)(?:\d{1,2}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+)(?!\d|,\d)(?:\.\d+)?"
_LEXER = re.compile(rf"(?P<digits>{_GROUPED}|\d+(?:\.\d+)?)|[^\W\d_]+")
_SUFFIX = re.compile(r"[^\W\d_]+")
_PERCENT_AFTER = re.compile(r"\s*%")
_INSIDE_IDENTIFIER = re.compile(r"(?:[^\W\d_]+-?|_)$")  # "ln55102", "ln-55102"


class NumberStyle(StrEnum):
    """How a number was written; only plain digits and small words can be parts of an ID."""

    DIGITS = auto()
    DECIMAL = auto()
    GROUPED = auto()
    WORDS = auto()


@dataclass(frozen=True, slots=True)
class NumberToken:
    """A number and its span in the text it was found in."""

    start: int
    end: int
    value: Decimal
    style: NumberStyle


class _Kind(Enum):
    DIGITS = auto()
    SMALL = auto()
    HUNDRED = auto()
    SCALE = auto()
    MODIFIER = auto()
    FIXED = auto()
    POINT = auto()
    AND = auto()
    A = auto()
    HALF = auto()
    OTHER = auto()


@dataclass(frozen=True, slots=True)
class _Item:
    start: int
    end: int
    word: str
    kind: _Kind
    value: Decimal = Decimal(0)


def rewrite_numbers(mapped: MappedText) -> tuple[MappedText, tuple[NumberToken, ...]]:
    """Write every number in plain digits; return the new text and its number tokens."""
    edits: list[Edit] = []
    tokens: list[NumberToken] = []
    shift = 0
    for found in find_numbers(mapped.text):
        written = mapped.text[found.start : found.end]
        if found.style in (NumberStyle.WORDS, NumberStyle.GROUPED):
            edits.append(Edit(found.start, found.end, format_number(found.value)))
            written = edits[-1].replacement
        start = found.start + shift
        tokens.append(NumberToken(start, start + len(written), found.value, found.style))
        shift += len(written) - (found.end - found.start)
    return mapped.rewrite(edits), tuple(tokens)


def format_number(value: Decimal) -> str:
    """Write a value in plain digits without an exponent or trailing zeros."""
    return f"{value.normalize():f}"


def find_numbers(text: str) -> list[NumberToken]:
    """Find every number in cleaned (lowercase) text, left to right, without overlap."""
    items = list(_lex(text))
    found: list[tuple[int, int, Decimal]] = []
    i = 0
    while i < len(items):
        parsed = None if _is_together(items, i) else _Parser(text, items).number(i)
        if parsed is None:
            i += 1
            continue
        value, end = parsed
        found.append((i, end, value))
        i = end
    return [
        NumberToken(items[i].start, items[end - 1].end, value, _style(items[i:end]))
        for (i, end, value), keep in zip(found, _anchored(text, items, found), strict=True)
        if keep
    ]


def _lex(text: str) -> Iterator[_Item]:
    """Split text into digit and word items, tagging the words the grammar knows."""
    previous: _Item | None = None
    for match in _LEXER.finditer(text):
        word, start, end = match.group(), match.start(), match.end()
        attached = previous is not None and previous.end == start
        if match["digits"]:
            kind, value = _classify_digits(text, start, end)
        elif attached and previous and _takes_scale(previous) and word in ATTACHED_SCALES:
            kind, value = _Kind.SCALE, Decimal(ATTACHED_SCALES[word])
        else:
            kind, value = _classify_word(word)
        previous = _Item(start, end, word, kind, value)
        yield previous


def _takes_scale(item: _Item) -> bool:
    """Return whether "k" or "l" after digits is a scale: in "2.5l", not at the end of a PAN."""
    return item.kind is _Kind.DIGITS and len(item.word.partition(".")[0]) <= 3


def _classify_digits(text: str, start: int, end: int) -> tuple[_Kind, Decimal]:
    """Accept digits unless they are part of an identifier such as ``ln55102`` or ``1234f``."""
    before = _INSIDE_IDENTIFIER.search(text, max(0, start - 12), start)
    if before and not _CURRENCY_BEFORE.search(text[max(0, start - 8) : start]):
        return _Kind.OTHER, Decimal(0)
    suffix = _SUFFIX.match(text, end)
    digits = _Item(start, end, text[start:end], _Kind.DIGITS)
    is_scale = suffix and suffix.group() in ATTACHED_SCALES and _takes_scale(digits)
    if suffix and len(suffix.group()) == 1 and not is_scale:
        return _Kind.OTHER, Decimal(0)
    return _Kind.DIGITS, Decimal(digits.word.replace(",", ""))


def _classify_word(word: str) -> tuple[_Kind, Decimal]:
    """Return the grammatical role and value of a word."""
    if word in SMALL:
        return _Kind.SMALL, Decimal(SMALL[word])
    if word in HUNDRED:
        return _Kind.HUNDRED, Decimal(100)
    if word in SCALES:
        return _Kind.SCALE, Decimal(SCALES[word])
    if word in MODIFIERS:
        return _Kind.MODIFIER, MODIFIERS[word]
    if word in FIXED:
        return _Kind.FIXED, FIXED[word]
    roles = {
        "point": _Kind.POINT,
        "dashamlav": _Kind.POINT,
        "and": _Kind.AND,
        "a": _Kind.A,
        "half": _Kind.HALF,
    }
    return roles.get(word, _Kind.OTHER), Decimal(0)


def _is_together(items: list[_Item], i: int) -> bool:
    """Return whether "saath" means "with" here ("aapke saath") rather than 60."""
    return items[i].word in TOGETHER and i > 0 and items[i - 1].word in TOGETHER_AFTER


def _style(items: list[_Item]) -> NumberStyle:
    if len(items) > 1 or items[0].kind is not _Kind.DIGITS:
        return NumberStyle.WORDS
    if "," in items[0].word:
        return NumberStyle.GROUPED
    return NumberStyle.DECIMAL if "." in items[0].word else NumberStyle.DIGITS


def _anchored(text: str, items: list[_Item], found: list[tuple[int, int, Decimal]]) -> list[bool]:
    """Decide which numbers are real, resolving words such as "do" from their context.

    A number made only of ambiguous words needs a unit or currency next to it, or must open a
    Hindi range whose end is itself a number ("do teen din").
    """
    keep = [False] * len(found)
    for n in range(len(found) - 1, -1, -1):
        i, end, value = found[n]
        if any(item.word not in AMBIGUOUS for item in items[i:end]):
            keep[n] = True
            continue
        start_at, end_at = items[i].start, items[end - 1].end
        if _UNIT_AFTER.match(text, end_at) or _CURRENCY_BEFORE.search(
            text[max(0, start_at - 8) : start_at]
        ):
            keep[n] = True
            continue
        if n + 1 < len(found) and keep[n + 1] and items[i].word not in TOGETHER:
            j, j_end, upper = found[n + 1]
            opens_range = (
                j == end
                and j_end == j + 1
                and items[i].word in HINDI_NUMBERS
                and items[j].word in HINDI_NUMBERS
                and value < upper <= 10
            )
            keep[n] = opens_range and text[end_at : items[j].start].strip(" -") == ""
    return keep


class _Parser:
    """Recursive-descent parser over items. Methods return (value, next index) or None."""

    def __init__(self, text: str, items: list[_Item]) -> None:
        self.text = text
        self.items = items

    def number(self, i: int) -> tuple[Decimal, int] | None:
        """Parse chunks with strictly decreasing scales: "do lakh pachaas hazaar paanch sau"."""
        total, end, limit = Decimal(0), i, None
        while True:
            start = end + 1 if limit is not None and self._at(end, _Kind.AND) else end
            part = self._chunk(start) if limit is None or self._linked(start) else None
            if part is None:
                break
            value, after = self._short_hundred(start, *part, scaled=limit is not None)
            if self._at(after, _Kind.SCALE):
                scaled = value * self.items[after].value
                if limit is not None and scaled >= limit:
                    break
                total, end, limit = total + scaled, after + 1, self.items[after].value
                continue
            if limit is None:
                return value, after
            if self._is_tail(value, limit, after, _AFTER_SCALE):
                return total + value, after
            break
        return (total, end) if end > i else None

    def _short_hundred(
        self, i: int, value: Decimal, end: int, *, scaled: bool
    ) -> tuple[Decimal, int]:
        """Read "four ninety nine" as 499, the way prices are spoken in Indian English.

        Only after a scale ("twelve thousand four ninety nine") or before a currency word, because
        elsewhere it is two numbers.
        """
        if end != i + 1 or ENGLISH_UNITS.get(self.items[i].word, 0) == 0:
            return value, end
        if not self._at(end, _Kind.SMALL) or self.items[end].word in HINDI_NUMBERS:
            return value, end
        tail = self._small(end)
        if tail is None or not 10 <= tail[0] < 100 or self._at(tail[1], _Kind.HUNDRED, _Kind.SCALE):
            return value, end
        if scaled or _CURRENCY_WORD.match(self.text, self.items[tail[1] - 1].end):
            return value * 100 + tail[0], tail[1]
        return value, end

    def _chunk(self, i: int) -> tuple[Decimal, int] | None:
        """Parse a value below one thousand, or any literal digits."""
        if i >= len(self.items):
            return None
        if self._is(i, _Kind.A) and self._at(i + 1, _Kind.SCALE):
            return Decimal(1), i + 1
        if self._is(i, _Kind.A) and self._at(i + 1, _Kind.HUNDRED):
            value, end = Decimal(100), i + 2
        elif self._is(i, _Kind.HUNDRED):
            value, end = Decimal(100), i + 1
        else:
            small = self._small(i)
            if small is None or not self._at(small[1], _Kind.HUNDRED):
                return small
            value, end = small[0] * 100, small[1] + 1
        has_and = self._at(end, _Kind.AND)
        start = end + 1 if has_and else end
        tail = self._small(start) if self._linked(start) else None
        stop = _AFTER_SCALE if has_and else _AFTER_HUNDRED
        if (
            tail
            and not self._at(tail[1], _Kind.HUNDRED)
            and self._is_tail(tail[0], Decimal(100), tail[1], stop)
        ):
            return value + tail[0], tail[1]
        return value, end

    def _small(self, i: int) -> tuple[Decimal, int] | None:
        """Parse a value below 100, literal digits, or a Hindi fraction such as "saade teen"."""
        if i >= len(self.items):
            return None
        item = self.items[i]
        if item.kind is _Kind.MODIFIER:
            if self._at(i + 1, _Kind.SMALL, _Kind.DIGITS):
                return self.items[i + 1].value + item.value, i + 2
            if item.value != Decimal("0.5") and self._at(i + 1, _Kind.HUNDRED, _Kind.SCALE):
                return 1 + item.value, i + 1  # "sava lakh" is 1.25 lakh
            return None
        if item.kind is _Kind.FIXED:
            return item.value, i + 1
        if item.kind is _Kind.HALF and _PERCENT_AFTER.match(self.text, item.end):
            return Decimal("0.5"), i + 1
        if item.kind not in (_Kind.SMALL, _Kind.DIGITS):
            return None
        value, end = item.value, i + 1
        if (
            item.word in ENGLISH_TENS
            and self._at(end, _Kind.SMALL)
            and ENGLISH_UNITS.get(self.items[end].word, 0) > 0
        ):
            value, end = value + self.items[end].value, end + 1
        return self._fraction(value, end)

    def _fraction(self, value: Decimal, end: int) -> tuple[Decimal, int]:
        """Extend a whole number with "point five two" or "and a half"."""
        if value != value.to_integral_value():
            return value, end
        if (
            self._at(end, _Kind.AND)
            and self._at(end + 1, _Kind.A)
            and self._at(end + 2, _Kind.HALF)
        ):
            return value + Decimal("0.5"), end + 3
        if not self._at(end, _Kind.POINT) or not self._at(end + 1, _Kind.SMALL, _Kind.DIGITS):
            return value, end
        digits, after = "", end + 1
        first = self.items[after]
        if first.kind is _Kind.DIGITS or first.value >= 10:
            tail = None if "." in first.word or "," in first.word else self._small(after)
            if tail is None:
                return value, end
            digits = first.word if first.kind is _Kind.DIGITS else format_number(tail[0])
            after = tail[1]
        else:
            while self._at(after, _Kind.SMALL) and self.items[after].value < 10 and len(digits) < 3:
                digits += format_number(self.items[after].value)
                after += 1
        return Decimal(f"{value:f}.{digits}"), after

    def _is_tail(self, value: Decimal, limit: Decimal, after: int, stop: re.Pattern[str]) -> bool:
        """Return whether a last, unscaled part belongs to the number before it.

        In "paanch hazaar das tareekh" the 10 is a date, so the number ends at 5000.
        """
        whole = value == value.to_integral_value()
        return whole and value < limit and not stop.match(self.text, self.items[after - 1].end)

    def _is(self, i: int, *kinds: _Kind) -> bool:
        return i < len(self.items) and self.items[i].kind in kinds

    def _linked(self, i: int) -> bool:
        """Return whether only spaces or hyphens separate item ``i`` from the one before."""
        if not 0 < i < len(self.items):
            return False
        return self.text[self.items[i - 1].end : self.items[i].start].strip(" -") == ""

    def _at(self, i: int, *kinds: _Kind) -> bool:
        return self._is(i, *kinds) and self._linked(i)
