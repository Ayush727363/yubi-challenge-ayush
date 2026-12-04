"""Finds account-specific facts in an utterance: figures of this loan, or its number."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from callguard.extract.binding import Binding, BindingStatus, RecordField
from callguard.extract.quantities import QuantityKind
from callguard.normalize import NormalizedText
from callguard.policy.models import DisclosureKind

_KINDS = {
    RecordField.EMI: DisclosureKind.EMI,
    RecordField.OUTSTANDING: DisclosureKind.OUTSTANDING,
    RecordField.DUE_DATE: DisclosureKind.DUE_DATE,
    RecordField.LATE_FEE: DisclosureKind.LATE_FEE,
    RecordField.RATE: DisclosureKind.RATE,
}
_LOAN_NUMBER_BEFORE = re.compile(
    r"\bloan\s+(?:account\s+|a/c\s+)?(?:number|no|id)\b[^\d.?!]{0,12}$"
)
_MIN_LOAN_DIGITS = 5


@dataclass(frozen=True, slots=True)
class Disclosure:
    """A fact about this account at an original span.

    ``kinds`` has more than one entry when the cue words leave open which figure it is.
    """

    kinds: frozenset[DisclosureKind]
    start: int
    end: int


def find_disclosures(
    text: NormalizedText, bindings: Sequence[Binding], loan_id: str | None
) -> tuple[Disclosure, ...]:
    """Return the account facts stated in an utterance, in order.

    General offers, and dates that are only a requested payment date, are not account facts.
    """
    found = []
    for binding in bindings:
        quantity = binding.quantity
        fields = (binding.field,) if binding.field else binding.candidates
        if quantity.generic or binding.weak or binding.status is BindingStatus.UNBOUND:
            continue
        kinds = frozenset(_KINDS[field] for field in fields if field)
        found.append(Disclosure(kinds, quantity.start, quantity.end))
    found += _loan_numbers(text, bindings, loan_id)
    return tuple(sorted(found, key=lambda d: (d.start, d.end)))


def _loan_numbers(
    text: NormalizedText, bindings: Sequence[Binding], loan_id: str | None
) -> list[Disclosure]:
    """Find the loan's own id, or without a record, a full number introduced as the loan number."""
    numeric = text.numeric.text
    kinds = frozenset({DisclosureKind.LOAN_ID})
    spans = []
    characters = re.sub(r"[^a-z0-9]", "", (loan_id or "").lower())
    if len(characters) >= _MIN_LOAN_DIGITS:
        pattern = r"[\s-]*".join(map(re.escape, characters))
        spans += [m.span() for m in re.finditer(rf"(?<!\w){pattern}(?!\w)", numeric)]
    for quantity in (b.quantity for b in bindings if b.quantity.kind is QuantityKind.IDENTIFIER):
        span = quantity.numeric_start, quantity.numeric_end
        before = numeric[max(0, span[0] - 40) : span[0]]
        if span[1] - span[0] >= _MIN_LOAN_DIGITS and _LOAN_NUMBER_BEFORE.search(before):
            spans.append(span)
    return [Disclosure(kinds, *text.numeric.to_original(*span)) for span in sorted(set(spans))]
