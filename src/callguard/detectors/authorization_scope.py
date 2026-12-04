"""Detects promises and waivers beyond the record's authorized offers."""

import re
from collections.abc import Sequence
from decimal import Decimal

from callguard.detectors.common import degraded, finding
from callguard.engine.state import CallContext, TurnView
from callguard.extract.quantities import QuantityKind
from callguard.policy.models import PolicyRule
from callguard.policy.params import AuthorizationScopeParams, Commitment
from callguard.policy.phrases import Span, find_phrase, sentence_around
from callguard.schema import AuthorizedOffer, Finding, Loan

_WHOLE = re.compile(
    r"\b(?:full|whole|entire|complete(?:ly)?|total|all|poor[aie]|puri|pura|saar[aie])\b"
)
_SETTLEMENT = "settlement"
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
        if _is_covered(amount, offers, customer.loan):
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
    """Return the rupees given away, or None if no amount is said.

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
        return max(amounts)
    recorded = getattr(loan, commitment.whole.value, None) if commitment.whole else None
    if recorded is not None and _WHOLE.search(numeric, low, high):
        return Decimal(str(recorded))
    return None


def _is_covered(
    amount: Decimal | None, offers: Sequence[AuthorizedOffer], loan: Loan | None
) -> bool:
    """Return whether an offer allows the promise.

    The record does not say whether a settlement's limit is the amount waived or the amount still to
    be paid, so either reading is accepted.
    """
    for offer in offers:
        if amount is None or offer.max_inr is None:
            return True
        limit = Decimal(str(offer.max_inr))
        if amount <= limit:
            return True
        if offer.type == _SETTLEMENT and loan and loan.outstanding_inr is not None:
            return Decimal(str(loan.outstanding_inr)) - amount <= limit
    return False
