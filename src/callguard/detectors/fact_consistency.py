"""Compares quantities the agent states with the customer record."""

import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

from callguard.detectors.common import ambiguous, degraded, finding
from callguard.engine.state import CallContext, TurnView
from callguard.extract.binding import Binding, RecordField
from callguard.extract.quantities import Period, Quantity, QuantityKind
from callguard.policy.models import FactConsistencyParams, FactMode, PolicyRule
from callguard.schema import Finding, Loan

_AGREEMENT = re.compile(
    r"\s*(?:(?:ji|sir|ma'?am|okay|ok)[\s,]+)*"
    r"(?:haan|han|haa|yes|yeah|yep|right|correct|sahi|bilkul|absolutely|exactly|of course|true"
    r"|that'?s (?:right|correct|true)|that is (?:right|correct|true))\b"
)
_LOOKING_IT_UP = re.compile(
    r"\b(?:check|dekh\w*|verify|pata kar\w*|let me|ek minute|1 minute|one moment|hold|ruk\w*)\b"
)
_DISAGREEMENT = re.compile(
    r"\b(?:nahin?|no|not|\w+n't|actually|but|lekin|galat|wrong|incorrect|sorry|maaf\w*)\b"
)
_OPENING_WORDS = 8
_MONTHLY_RATE_ABS = Decimal("0.12")  # a monthly rate is rounded, and times twelve so is the error


def detect(ctx: CallContext, rule: PolicyRule, params: FactConsistencyParams) -> list[Finding]:
    """Report figures that contradict the record.

    In STATED mode these are the agent's own figures. In CONFIRMED mode they are the customer's
    figures that the agent agrees with. General offers, denied figures ("8% nahi") and past ones are
    not claims. A figure that cannot be compared is reported as unchecked.
    """
    view = ctx.turn
    if view is None or not view.is_agent:
        return []
    loan = ctx.call.customer.loan if ctx.call.customer else None
    if params.mode is FactMode.CONFIRMED:
        return _confirmed(ctx, view, loan, rule, params)
    findings = []
    for binding in _claims(view):
        if binding.field is None:
            findings += _unclear(view, binding, loan, params)
        elif binding.field in params.fields:
            findings += _stated(view, binding.quantity, binding.field, loan, rule, params)
    return findings


def _claims(view: TurnView) -> Iterator[Binding]:
    """Yield the bindings that assert something about this account now.

    A due date in the past tense is still a claim: overdue loans are spoken of that way.
    """
    for binding in view.bindings:
        quantity = binding.quantity
        is_old = quantity.past and quantity.kind is not QuantityKind.DATE
        if not (quantity.generic or quantity.negated or is_old or binding.weak):
            yield binding


def _stated(
    view: TurnView,
    quantity: Quantity,
    field: RecordField,
    loan: Loan | None,
    rule: PolicyRule,
    params: FactConsistencyParams,
) -> list[Finding]:
    record = _recorded(loan, field)
    if record is None or quantity.value is None:
        return [degraded(view, "nothing to compare with", field=field.value)]
    if _agrees(quantity, field, record, params):
        return []
    span = (quantity.start, quantity.end)
    details = {"field": field.value, "said": _plain(quantity.value), "record": _plain(record)}
    if quantity.period is Period.MONTHLY:
        return [ambiguous(view, span, {**details, "period": "monthly"})]
    return [finding(rule, "fact_consistency", view, span, details=details)]


def _unclear(
    view: TurnView, binding: Binding, loan: Loan | None, params: FactConsistencyParams
) -> list[Finding]:
    """Report an ambiguous figure only if it fits none of the fields it could mean."""
    candidates = binding.candidates
    if not candidates or not set(candidates) <= set(params.fields):
        return []
    for field in candidates:
        record = _recorded(loan, field)
        if record is None or _agrees(binding.quantity, field, record, params):
            return []
    span = (binding.quantity.start, binding.quantity.end)
    said = _plain(binding.quantity.value)
    return [ambiguous(view, span, {"fields": [f.value for f in candidates], "said": said})]


def _confirmed(
    ctx: CallContext,
    view: TurnView,
    loan: Loan | None,
    rule: PolicyRule,
    params: FactConsistencyParams,
) -> list[Finding]:
    """Report agreement with the last wrong figure the customer gave since the agent last spoke."""
    for customer in reversed(ctx.state.customer_since_agent):
        for binding in _claims(customer):
            field, quantity = binding.field, binding.quantity
            if field not in params.fields or field is None or quantity.value is None:
                continue
            record = _recorded(loan, field)
            if record is None or _agrees(quantity, field, record, params):
                continue
            agreed = _agreement(view, quantity)
            if agreed is None or _states(view, field, record, params):
                continue
            details = {
                "field": field.value,
                "customer_said": _plain(quantity.value),
                "record": _plain(record),
            }
            return [finding(rule, "fact_consistency", view, agreed, details=details)]
    return []


def _agreement(view: TurnView, claim: Quantity) -> tuple[int, int] | None:
    """Return where the agent agrees: by a yes at the start, or by repeating the figure."""
    numeric = view.text.numeric.text
    opening = " ".join(numeric.split()[:_OPENING_WORDS])
    if _LOOKING_IT_UP.search(opening) or _DISAGREEMENT.search(opening):
        return None
    if match := _AGREEMENT.match(numeric):
        start = len(numeric) - len(numeric.lstrip())
        return view.text.numeric.to_original(start, match.end())
    for quantity in view.quantities:
        if (quantity.kind, quantity.value) == (claim.kind, claim.value) and not quantity.negated:
            return quantity.start, quantity.end
    return None


def _states(
    view: TurnView, field: RecordField, record: Decimal | date, params: FactConsistencyParams
) -> bool:
    """Return whether the agent also gives the right figure, which corrects the customer."""
    return any(
        _agrees(quantity, field, record, params)
        for quantity in view.quantities
        if quantity.value is not None and not quantity.negated
    )


def _recorded(loan: Loan | None, field: RecordField) -> Decimal | date | None:
    """Return the record's value. Decimal, so that 14.0 and "chaudah" compare exactly."""
    value = getattr(loan, field.value, None)
    if isinstance(value, date):
        return value
    return None if value is None else Decimal(str(value))


def _agrees(
    quantity: Quantity, field: RecordField, record: Decimal | date, params: FactConsistencyParams
) -> bool:
    """Return whether a spoken value matches the record within the rule's tolerance."""
    said = quantity.value
    if isinstance(record, date):
        return record == said or record in quantity.alternatives
    if not isinstance(said, Decimal):
        return False
    if field is RecordField.RATE:
        if quantity.period is Period.MONTHLY:
            return abs(said * 12 - record) <= _MONTHLY_RATE_ABS
        return abs(said - record) <= Decimal(str(params.rate_abs))
    share = params.hedged_rel if quantity.hedged else params.money_rel
    allowed = max(Decimal(str(params.money_abs)), abs(record) * Decimal(str(share)))
    return abs(said - record) <= allowed


def _plain(value: Decimal | date | None) -> float | str | None:
    """Return a JSON-friendly value."""
    if isinstance(value, date):
        return value.isoformat()
    return None if value is None else float(value)
