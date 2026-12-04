"""Binds each quantity to a customer-record field using nearby cue words (SPEC 7).

The nearest cue within six words wins, looking inside the quantity's own clause first. An amount may
take a cue from another clause only if no other quantity there states it. If two different cues are
equally near, the binding is ambiguous and must not produce a CRITICAL finding.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum, auto
from typing import NamedTuple

from callguard.extract.quantities import Quantity, QuantityKind, clause_boundaries
from callguard.normalize import NormalizedText


class RecordField(StrEnum):
    """Fields of the loan record. Values match the attribute names of ``schema.Loan``."""

    RATE = "interest_rate_pct"
    EMI = "emi_inr"
    OUTSTANDING = "outstanding_inr"
    LATE_FEE = "late_fee_inr"
    DUE_DATE = "due_date"


class BindingStatus(StrEnum):
    """Result of looking for a cue."""

    BOUND = auto()
    AMBIGUOUS = auto()
    UNBOUND = auto()


@dataclass(frozen=True, slots=True)
class Binding:
    """A quantity and the field it states, if any.

    ``weak`` marks a due date bound only by "tak" or "before", which may be a requested payment date
    rather than a claim about the contract. ``candidates`` lists the fields of an ambiguous binding.
    """

    quantity: Quantity
    status: BindingStatus
    field: RecordField | None = None
    weak: bool = False
    candidates: tuple[RecordField, ...] = ()


@dataclass(frozen=True, slots=True)
class _Cue:
    start: int
    end: int
    field: RecordField | None  # None: names something that is not in the record
    weak: bool = False


class _Rank(NamedTuple):
    """How good a cue is for a quantity; smaller is better."""

    weak: bool
    other_clause: bool
    distance: int


_WINDOW = 6
_WINDOW_CHARS = 150  # more than six words ever need; keeps long turns linear

# Order matters: at the same position the first alternative wins, so longer phrases come first.
_CUES: tuple[tuple[str, RecordField | None, bool], ...] = (
    (
        r"processing (?:fees?|charges?)|bounce charges?|service charges?|foreclosure(?: charges?)?"
        r"|loan amount|top\s?up|credit (?:limit|score)|cibil|discount|waivers?|waived?|waive off"
        r"|chhoot|chhut|maafi|maaf(?! kijiye| karein| karna| kariye)|gst|tax|cashback"
        r"|settlements?|settle|insurance|salary|income"
        r"|principal|down payment|paid|received|total(?! (?:due|payable|outstanding|baaki|baki)\b)"
        # Several instalments together: the amount near them is usually their sum.
        r"|emis(?!.{0,25}\beach\b)|installments(?!.{0,25}\beach\b)|kisht(?:en|on)",
        None,
        False,
    ),
    (
        r"late (?:payment )?(?:fees?|charges?)|penal(?:ty)?(?: charges?)?|jurmana|charges?",
        RecordField.LATE_FEE,
        False,
    ),
    (
        r"total (?:due|payable|outstanding|baaki|baki)|amount due"
        r"|outstanding(?: amount| balance| total)?"
        r"|baaki|baki|bakaya|balance|remaining|dues",
        RecordField.OUTSTANDING,
        False,
    ),
    (
        r"emis?|kisht|kist|qist|installments?|instalments?|monthly payment",
        RecordField.EMI,
        False,
    ),
    (
        r"rate of interest|interest rate|interest|rate|byaa?j|biyaa?j|vyaa?j|roi|apr",
        RecordField.RATE,
        False,
    ),
    (
        r"due date|due|last date|deadline|(?:aakhri|akhri|antim) (?:tareekh|tarikh|date|din)",
        RecordField.DUE_DATE,
        False,
    ),
    (r"tak|before|by|se pehle", RecordField.DUE_DATE, True),
)
_CUE_PATTERN = re.compile(
    "|".join(rf"(?P<c{i}>\b(?:{pattern})\b)" for i, (pattern, _, _) in enumerate(_CUES))
)
_WORD = re.compile(r"[^\W_]+(?:[.,/]\d+)*")


def bind_quantities(text: NormalizedText, quantities: Sequence[Quantity]) -> tuple[Binding, ...]:
    """Return one binding per quantity, in the same order."""
    numeric = text.numeric.text
    cues = _find_cues(numeric)
    boundaries = clause_boundaries(numeric)
    starts = [cue.start for cue in cues]
    nearest = []
    for quantity in quantities:
        low = bisect_left(starts, quantity.numeric_start - _WINDOW_CHARS)
        high = bisect_right(starts, quantity.numeric_end + _WINDOW_CHARS)
        nearest.append(_nearest(numeric, cues[low:high], boundaries, quantity))
    claimed: dict[_Cue, _Rank] = {}
    for quantity, (rank, winners) in zip(quantities, nearest, strict=True):
        # "Pehle EMI 11000 thi, ab 12499 hai": the old figure must not keep "EMI" from the new one.
        is_current = not (quantity.past or quantity.negated)
        if is_current and len({cue.field for cue in winners}) == 1:
            for cue in winners:
                claimed[cue] = min(rank, claimed.get(cue, rank))
    return tuple(
        _resolve(quantity, _unclaimed(quantity, winners, rank, claimed))
        for quantity, (rank, winners) in zip(quantities, nearest, strict=True)
    )


def _find_cues(numeric: str) -> list[_Cue]:
    cues = []
    for match in _CUE_PATTERN.finditer(numeric):
        _, field, weak = _CUES[int(str(match.lastgroup)[1:])]
        cues.append(_Cue(match.start(), match.end(), field, weak))
    return cues


def _competes(cue: _Cue, kind: QuantityKind) -> bool:
    """Return whether a cue can explain a quantity of this kind, rightly or as a distractor.

    A percentage fits only the rate and a date only the due date, so cues for money fields are
    ignored. For money every cue counts: in "interest 3000 on your EMI" the 3000 is not the EMI.
    """
    if kind is QuantityKind.DATE:
        return cue.field is RecordField.DUE_DATE
    if kind is QuantityKind.PERCENT:
        return cue.field in (RecordField.RATE, RecordField.LATE_FEE, None)
    if kind in (QuantityKind.MONEY, QuantityKind.NUMBER):
        return cue.field is not RecordField.DUE_DATE
    return False


def _nearest(
    numeric: str, cues: list[_Cue], boundaries: list[int], quantity: Quantity
) -> tuple[_Rank, list[_Cue]]:
    """Return the cues at the smallest distance, preferring the same clause and strong cues."""
    reachable = []
    for cue in cues:
        if not _competes(cue, quantity.kind) or _overlaps(cue, quantity):
            continue
        low, high = sorted([(cue.start, cue.end), (quantity.numeric_start, quantity.numeric_end)])
        distance = len(_WORD.findall(numeric, low[1], high[0])) + 1
        if distance <= _WINDOW:
            other_clause = bisect_left(boundaries, low[1]) < bisect_left(boundaries, high[0])
            reachable.append((_Rank(cue.weak, other_clause, distance), cue))
    if not reachable:
        return _Rank(False, False, 0), []
    best = min(rank for rank, _ in reachable)
    return best, [cue for rank, cue in reachable if rank == best]


def _overlaps(cue: _Cue, quantity: Quantity) -> bool:
    return cue.start < quantity.numeric_end and quantity.numeric_start < cue.end


def _unclaimed(
    quantity: Quantity, winners: list[_Cue], rank: _Rank, claimed: dict[_Cue, _Rank]
) -> list[_Cue]:
    """Give up cues that clearly belong to another quantity.

    In "EMI 12499 outstanding 245000" the first number is next to both cues, but "outstanding" is
    the only cue next to the second. In "pay 5000 to late fee 750" the late fee is the 750.
    """
    is_amount = quantity.kind in (QuantityKind.MONEY, QuantityKind.NUMBER)
    if rank.other_clause and is_amount:
        return [cue for cue in winners if claimed.get(cue, rank) >= rank]
    if len({cue.field for cue in winners}) < 2:
        return winners
    free = [cue for cue in winners if cue not in claimed or claimed[cue] > rank]
    return free or winners


def _resolve(quantity: Quantity, winners: list[_Cue]) -> Binding:
    fields = {cue.field for cue in winners}
    if len(fields) > 1:
        candidates = tuple(sorted(f for f in fields if f is not None))
        return Binding(quantity, BindingStatus.AMBIGUOUS, candidates=candidates)
    field = next(iter(fields), None)
    if field is None or not _plausible(quantity, field):
        return Binding(quantity, BindingStatus.UNBOUND)
    return Binding(quantity, BindingStatus.BOUND, field, weak=all(cue.weak for cue in winners))


def _plausible(quantity: Quantity, field: RecordField) -> bool:
    """Return whether the unit, or for a bare number the size, fits the field."""
    if quantity.kind is QuantityKind.PERCENT:
        return field is RecordField.RATE
    if quantity.kind is QuantityKind.MONEY:
        return field is not RecordField.RATE
    if quantity.kind is QuantityKind.NUMBER and isinstance(quantity.value, Decimal):
        if field is RecordField.RATE:
            return 0 < quantity.value <= 100
        return quantity.value >= 100  # "EMI number 3" style figures are not rupee amounts
    return quantity.kind is QuantityKind.DATE
