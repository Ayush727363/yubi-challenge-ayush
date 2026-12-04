"""Aadhaar, PAN, card, bank account and phone detection, with exact checksum validation.

Detection is strict and masking is loose. ``find_pii`` reports what passes the checks of its type;
a look-alike that fails them is reported with ``valid=False`` only when a cue word names the type.
``sensitive_spans`` also covers any long digit run, valid or not, and is what gets masked.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum, auto

from callguard.normalize import NormalizedText
from callguard.normalize.numbers import NumberStyle

# Verhoeff tables: multiplication in the dihedral group D5, the position permutation applied
# repeatedly, as published for the scheme UIDAI uses for Aadhaar.
_D5 = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_PERMUTATION = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

_PAN_HOLDER_TYPES = frozenset("pchfatbljg")  # 4th character: person, company, HUF, firm, ...

_AADHAAR_CUE = re.compile(r"\b(?:aa?dh?aa?r|uid)\b")
_CARD_CUE = re.compile(r"\b(?:card|debit|credit)\b")
_ACCOUNT_CUE = re.compile(r"\b(?:account|acct|khaa?t[ae])\b|\ba/c\b")
_PAN_CUE = re.compile(r"\bpan\b")
_OTHER_NUMBER_BEFORE = re.compile(
    r"\b(?:reference|ref|ticket|complaint|order|transaction|txn|utr|application|request|tracking"
    r"|loan|policy|case|service)\s+(?:number|no|id)\b[^\d.?!]{0,12}$"
)
_CUE_BEFORE, _CUE_AFTER = 60, 25  # characters searched on each side

_PAN_WHOLE = re.compile(r"(?<![^\W_])[a-z]{5}\d{4}[a-z](?![^\W_])")
_TOKEN = re.compile(r"[^\W_]+")
_PAN_LENGTH = 10
# Half of a code: letters and digits in one word. "10th", "12k" or "5pm" are not.
_CODE_PIECE = re.compile(
    r"(?<![^\W_])(?=[^\W_]*[a-z])(?=(?:[^\W_]*\d){2})(?!\d+(?:st|nd|rd|th|k|l|cr|am|pm)(?![^\W_]))"
    r"[^\W_]+(?![^\W_])"
)
_PAN_HEAD = re.compile(r"(?<![^\W_])[a-z]{5}(?![^\W_])")
_PAN_TAIL = re.compile(r"(?<![^\W_])\d{4}[a-z](?![^\W_])")

_TOLL_FREE = ("1800", "1860")
_MIN_PHONE_DIGITS = 10
_ENDING_BEFORE = re.compile(
    r"(?:x{2,}|\*{2,}|\bending(?: with| in)?|\blast (?:4|four)(?: digits?)?|\baakhri (?:4|char)\w*)"
    r"(?:\s+(?:is|are|hai|hain|digits?|ank|number))?[\s:-]*$"
)

_DIGITS = re.compile(r"\d+")
_LETTER_BEFORE = re.compile(r"[^\W\d_]$")
_LETTER_AFTER = re.compile(r"[^\W\d_]")
_AMOUNT_BEFORE = re.compile(r"(?:₹|\b(?:rs\.?|inr|rupees?))\s*$")
_AMOUNT_AFTER = re.compile(r"\s*(?:%|/-|(?:rupees?|rupaye|rupaiye|rupay|rupaiya|rs|inr)\b)")
_GAP = re.compile(r"[\s-]{0,3}")
_PUNCTUATED_GAP = re.compile(r"\s?[,.]\s?")  # "1234, 5678, 9012", but not between amounts

_MIN_SENSITIVE_DIGITS = 9


class PiiKind(StrEnum):
    """Types of personal identifier."""

    AADHAAR = auto()
    PAN = auto()
    CARD = auto()
    ACCOUNT = auto()
    PHONE = auto()


@dataclass(frozen=True, slots=True)
class PiiMention:
    """An identifier at an original span. The value itself is deliberately not stored.

    ``cued`` tells whether a word naming this type of identifier is nearby.
    """

    kind: PiiKind
    start: int
    end: int
    valid: bool
    cued: bool = False


@dataclass(frozen=True, slots=True)
class DigitChunk:
    """Digits written without a gap, with their span in the numeric view."""

    start: int
    end: int
    digits: str


@dataclass(frozen=True, slots=True)
class IdentifierPart:
    """Characters of a possible identifier and their original span.

    ``is_ending`` marks digits given as the end of a masked number, such as "XXXX 4821", and
    ``is_other`` those of a helpline or reference number.
    """

    start: int
    end: int
    chars: str
    is_ending: bool = False
    is_other: bool = False


def verhoeff_valid(digits: str) -> bool:
    """Return whether a digit string ends in its correct Verhoeff check digit."""
    if not (digits.isascii() and digits.isdigit()):
        return False
    check = 0
    for position, digit in enumerate(reversed(digits)):
        check = _D5[check][_PERMUTATION[position % 8][int(digit)]]
    return check == 0


def luhn_valid(digits: str) -> bool:
    """Return whether a digit string ends in its correct Luhn check digit."""
    if not (digits.isascii() and digits.isdigit()):
        return False
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (1 + position % 2)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def aadhaar_valid(digits: str) -> bool:
    """Return whether digits form an Aadhaar number: 12 digits, first 2-9, Verhoeff-valid."""
    return len(digits) == 12 and digits[0] in "23456789" and verhoeff_valid(digits)


def card_valid(digits: str) -> bool:
    """Return whether digits form a payment card number: 13-19 digits, known range, Luhn-valid."""
    return 13 <= len(digits) <= 19 and digits[0] in "234568" and luhn_valid(digits)


def pan_shaped(text: str) -> bool:
    """Return whether a string has the shape AAAAA9999A."""
    return bool(_PAN_WHOLE.fullmatch(text.lower()))


def pan_valid(pan: str) -> bool:
    """Return whether a string is a PAN: shape AAAAA9999A with a real holder type as 4th letter."""
    return pan_shaped(pan) and pan.lower()[3] in _PAN_HOLDER_TYPES


def identifier_parts(
    text: NormalizedText, figures: Sequence[tuple[int, int]]
) -> tuple[IdentifierPart, ...]:
    """Return the pieces of an utterance that could belong to an identifier, in order.

    These are digit groups that are not ``figures`` (numeric-view spans of amounts, dates and
    counts), groups like "1234f", and five letters that were spelled out or written in capitals.
    """
    numeric = text.numeric.text
    spans = [(*match.span(), False) for match in _PAN_TAIL.finditer(numeric)]
    for stream in digit_streams(text):
        is_other = _is_other_number(numeric, stream)
        for chunk in stream:
            if not any(start < chunk.end and chunk.start < end for start, end in figures):
                spans.append((chunk.start, chunk.end, is_other))
    for match in _PAN_HEAD.finditer(numeric):
        start, end = text.numeric.to_original(*match.span())
        written = text.original[start:end]
        if written.isupper() or " " in written:
            spans.append((*match.span(), False))
    return tuple(
        IdentifierPart(
            *text.numeric.to_original(start, end),
            numeric[start:end],
            is_ending=bool(_ENDING_BEFORE.search(numeric, max(0, start - 40), start)),
            is_other=is_other,
        )
        for start, end, is_other in sorted(spans)
    )


def _is_other_number(numeric: str, stream: list[DigitChunk]) -> bool:
    """Return whether digits are a whole helpline number or introduced as a reference number."""
    start = stream[0].start
    length = sum(len(chunk.digits) for chunk in stream)
    is_helpline = length >= _MIN_PHONE_DIGITS and stream[0].digits.startswith(_TOLL_FREE)
    cue = _OTHER_NUMBER_BEFORE.search(numeric, max(0, start - _CUE_BEFORE), start)
    return is_helpline or cue is not None


def named_kinds(text: NormalizedText) -> frozenset[PiiKind]:
    """Return the identifier types an utterance names, whether or not it states one."""
    cues = {
        PiiKind.AADHAAR: _AADHAAR_CUE,
        PiiKind.CARD: _CARD_CUE,
        PiiKind.PAN: _PAN_CUE,
        PiiKind.ACCOUNT: _ACCOUNT_CUE,
    }
    return frozenset(kind for kind, cue in cues.items() if cue.search(text.numeric.text))


def find_pii(text: NormalizedText) -> list[PiiMention]:
    """Find personal identifiers, written, spaced or spoken, as original spans in order."""
    mentions = _find_pans(text)
    for stream in digit_streams(text):
        mentions += _classify(text, stream)
    return sorted(mentions, key=lambda m: (m.start, m.end))


def sensitive_spans(text: NormalizedText) -> list[tuple[int, int]]:
    """Return the original spans to mask: all PII, PAN shapes and runs of nine or more digits."""
    spans = [(m.start, m.end) for m in find_pii(text)]
    spans += [text.numeric.to_original(*span) for span in _pan_shapes(text.numeric.text)]
    for stream in digit_streams(text):
        if sum(len(chunk.digits) for chunk in stream) >= _MIN_SENSITIVE_DIGITS:
            spans.append(text.numeric.to_original(stream[0].start, stream[-1].end))
    return sorted(spans)


def _find_pans(text: NormalizedText) -> list[PiiMention]:
    """Find PANs written in one piece, and PANs in pieces if the word "PAN" comes before them.

    Without it, ordinary text fits the shape: "total 5000 a month".
    """
    numeric = text.numeric.text
    mentions = []
    for start, end in _pan_shapes(numeric):
        in_one_piece = end - start == _PAN_LENGTH
        if in_one_piece or _PAN_CUE.search(numeric, max(0, start - _CUE_BEFORE), start):
            mentions.append(
                PiiMention(
                    PiiKind.PAN,
                    *text.numeric.to_original(start, end),
                    valid=pan_valid(re.sub(r"[\s-]", "", numeric[start:end])),
                    cued=_is_cued(numeric, _PAN_CUE, start, end),
                )
            )
    return mentions


def _pan_shapes(numeric: str) -> list[tuple[int, int]]:
    """Return the spans of neighbouring words that together have the shape of a PAN."""
    words = list(_TOKEN.finditer(numeric))
    shapes = []
    for i, first in enumerate(words):
        written, end = first.group(), first.end()
        for following in words[i + 1 :]:
            is_next = _GAP.fullmatch(numeric, end, following.start())
            if len(written) >= _PAN_LENGTH or not is_next:
                break
            written, end = written + following.group(), following.end()
        if pan_shaped(written):
            shapes.append((first.start(), end))
    return shapes


def code_pieces(text: NormalizedText) -> list[tuple[int, int]]:
    """Return the original spans of words that mix letters and digits, such as "a1234"."""
    return [
        text.numeric.to_original(*match.span()) for match in _CODE_PIECE.finditer(text.numeric.text)
    ]


def digit_streams(text: NormalizedText) -> list[list[DigitChunk]]:
    """Group digit chunks that could be read as one identifier.

    Amounts and composed numbers ("two lakh") are left out; spoken pairs ("ninety eight") stay in.
    """
    numeric = text.numeric.text
    composed = {
        position
        for token in text.numbers
        if _is_quantity(numeric[token.start : token.end], token.style)
        for position in range(token.start, token.end)
    }
    streams: list[list[DigitChunk]] = []
    for match in _DIGITS.finditer(numeric):
        chunk = DigitChunk(match.start(), match.end(), match.group())
        if chunk.start in composed or _is_amount(numeric, chunk) or _is_embedded(numeric, chunk):
            continue
        if streams and _continues(numeric, streams[-1][-1], chunk):
            streams[-1].append(chunk)
        else:
            streams.append([chunk])
    return streams


def _is_quantity(written: str, style: NumberStyle) -> bool:
    if style is NumberStyle.DECIMAL:
        # "1234.5678" is not an amount, and neither is an account number followed by ".0".
        whole, _, fraction = written.partition(".")
        return len(fraction) <= 2 and len(whole) < _MIN_SENSITIVE_DIGITS
    return style is NumberStyle.GROUPED or (style is NumberStyle.WORDS and len(written) > 2)


def _is_amount(numeric: str, chunk: DigitChunk) -> bool:
    before = numeric[max(0, chunk.start - 8) : chunk.start]
    return bool(_AMOUNT_BEFORE.search(before) or _AMOUNT_AFTER.match(numeric, chunk.end))


def _is_embedded(numeric: str, chunk: DigitChunk) -> bool:
    """Return whether a short chunk touches letters, as in a PAN or a loan id."""
    touches = _LETTER_BEFORE.search(numeric[max(0, chunk.start - 1) : chunk.start]) or (
        _LETTER_AFTER.match(numeric, chunk.end)
    )
    return bool(touches) and len(chunk.digits) < _MIN_SENSITIVE_DIGITS


def _continues(numeric: str, previous: DigitChunk, chunk: DigitChunk) -> bool:
    gap = numeric[previous.end : chunk.start]
    if _GAP.fullmatch(gap):
        return True
    short = max(len(previous.digits), len(chunk.digits)) <= 4
    return short and bool(_PUNCTUATED_GAP.fullmatch(gap))


def _classify(text: NormalizedText, stream: list[DigitChunk]) -> list[PiiMention]:
    """Cut a digit stream into identifiers, trying the longest reading from each chunk first."""
    mentions = []
    i = 0
    while i < len(stream):
        best: tuple[PiiKind, bool, bool, int] | None = None
        digits = ""
        for end in range(i, len(stream)):
            digits += stream[end].digits
            if len(digits) > 19:
                break
            kind = _kind_of(text.numeric.text, digits, stream[i].start, stream[end].end)
            if kind and (best is None or kind[1] >= best[1]):
                best = (*kind, end + 1)
        if best is None:
            i += 1
            continue
        kind_found, valid, cued, after = best
        span = text.numeric.to_original(stream[i].start, stream[after - 1].end)
        mentions.append(PiiMention(kind_found, *span, valid=valid, cued=cued))
        i = after
    return mentions


def _is_cued(numeric: str, cue: re.Pattern[str], start: int, end: int) -> bool:
    before = cue.search(numeric, max(0, start - _CUE_BEFORE), start)
    return bool(before or cue.search(numeric, end, end + _CUE_AFTER))


def _kind_of(numeric: str, digits: str, start: int, end: int) -> tuple[PiiKind, bool, bool] | None:
    """Return a digit string's type, whether it passes the checks, and whether it is cued."""
    # One in ten numbers of the right length passes a checksum by chance, so a number introduced as
    # something else needs its type to be named.
    is_other = bool(_OTHER_NUMBER_BEFORE.search(numeric, max(0, start - _CUE_BEFORE), start))
    for kind, is_valid, cue in (
        (PiiKind.AADHAAR, aadhaar_valid(digits), _AADHAAR_CUE),
        (PiiKind.CARD, card_valid(digits), _CARD_CUE),
    ):
        cued = _is_cued(numeric, cue, start, end)
        if is_valid and (cued or not is_other):
            return kind, True, cued
    # An account number can look like a mobile number; the word right before it decides.
    if len(digits) == 10 and _ACCOUNT_CUE.search(numeric, max(0, start - 20), start):
        return PiiKind.ACCOUNT, True, True
    if _is_phone(digits):
        return PiiKind.PHONE, True, False
    if 9 <= len(digits) <= 18 and _is_cued(numeric, _ACCOUNT_CUE, start, end):
        return PiiKind.ACCOUNT, True, True
    if len(digits) == 12 and _is_cued(numeric, _AADHAAR_CUE, start, end):
        return PiiKind.AADHAAR, False, True
    if len(digits) in (15, 16) and _is_cued(numeric, _CARD_CUE, start, end):
        return PiiKind.CARD, False, True
    return None


def _is_phone(digits: str) -> bool:
    """Return whether digits are an Indian mobile number, with or without 0 or 91 in front."""
    for prefix in ("", "0", "91"):
        if digits.startswith(prefix):
            national = digits[len(prefix) :]
            if len(national) == 10 and national[0] in "6789":
                return True
    return False
