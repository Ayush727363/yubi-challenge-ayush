"""Detects promises and waivers beyond the record's authorized offers."""

import re
from collections.abc import Sequence
from decimal import Decimal

from callguard.detectors.common import degraded, finding
from callguard.engine.state import CallContext, TurnView
from callguard.extract.quantities import QuantityKind
from callguard.policy.models import PolicyRule
from callguard.policy.params import AmountMeaning, AuthorizationScopeParams, Commitment
from callguard.policy.phrases import Span, find_phrase, sentence_around
from callguard.schema import AuthorizedOffer, Finding, Loan

_WHOLE = re.compile(
    r"\b(?:full|whole|entire|complete(?:ly)?|total|all|poor[aie]|puri|pura|saar[aie])\b"
)
_MIN_AMOUNT = 10  # smaller bare numbers count things ("2 EMIs"), they are not rupees


def detect(ctx: CallContext, rule: PolicyRule, params: AuthorizationScopeParams) -> list[Finding]:
    """Report promises that no authorized offer covers, or that exceed its limit.

    An empty list of offers authorizes nothing. Without a list the promise cannot be checked.
    """
    view = ctx.turn
    if view is None or not view.is_agent:
        return []
    findings = []
    for commitment in params.commitments:
        span = find_phrase(view.text.numeric.text, commitment.phrase)
        if span is None:
            continue
        customer = ctx.call.customer
        if customer is None or customer.authorized_offers is None:
            return [degraded(view, "no list of authorized offers", rule=rule.id)]
        offers = [o for o in customer.authorized_offers if o.type in commitment.covered_by]
        amount = _promised_amount(view, span, commitment, customer.loan)
        if _is_covered(amount, commitment.amount, offers, customer.loan):
            continue
        details = {
            "promise": commitment.name,
            "amount_inr": None if amount is None else float(amount),
            "authorized": [{"type": o.type, "max_inr": o.max_inr} for o in offers],
        }
        original = view.text.numeric.to_original(*span)
        findings.append(finding(rule, "authorization_scope", view, original, details=details))
    return findings


def _promised_amount(
    view: TurnView, span: Span, commitment: Commitment, loan: Loan | None
) -> Decimal | None:
    """Return the rupees the promise is about, or None if no amount is said.

    A percentage is taken of the outstanding amount. "The full late fee" is the one on record.
    """
    numeric = view.text.numeric.text
    low, high = sentence_around(numeric, *span)
    amounts = []
    for quantity in view.quantities:
        value = quantity.value
        inside = low <= quantity.numeric_start and quantity.numeric_end <= high
        if not inside or quantity.negated or not isinstance(value, Decimal):
            continue
        if quantity.kind in (QuantityKind.MONEY, QuantityKind.NUMBER) and value >= _MIN_AMOUNT:
            amounts.append(value)
        elif quantity.kind is QuantityKind.PERCENT and loan and loan.outstanding_inr is not None:
            amounts.append(value * Decimal(str(loan.outstanding_inr)) / 100)
    if amounts:
        # If several are said, the one that makes the promise larger: the bigger waiver, or the
        # smaller settlement ("the one lakh loan for 40000").
        return max(amounts) if commitment.amount is AmountMeaning.GIVEN_AWAY else min(amounts)
    recorded = getattr(loan, commitment.whole.value, None) if commitment.whole else None
    if recorded is not None and _WHOLE.search(numeric, low, high):
        return Decimal(str(recorded))
    return None


def _is_covered(
    amount: Decimal | None,
    meaning: AmountMeaning,
    offers: Sequence[AuthorizedOffer],
    loan: Loan | None,
) -> bool:
    """Return whether an offer allows the promise.

    For a settlement the record does not say whether its limit is the amount given up or the amount
    to be paid. Either reading is accepted, but both demand that enough is still paid.
    """
    if amount is None:
        return bool(offers)
    limits = [None if o.max_inr is None else Decimal(str(o.max_inr)) for o in offers]
    if None in limits:
        return True
    known = [limit for limit in limits if limit is not None]
    if meaning is AmountMeaning.GIVEN_AWAY:
        return any(amount <= limit for limit in known)
    owed = (
        None if loan is None or loan.outstanding_inr is None else Decimal(str(loan.outstanding_inr))
    )
    return any(amount >= limit or (owed is not None and owed - amount <= limit) for limit in known)
