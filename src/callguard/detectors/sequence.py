"""Detects broken ordering, such as account data before identity verification."""

from callguard.detectors.common import degraded, finding
from callguard.engine.state import CallContext, TurnView
from callguard.policy.models import PolicyRule
from callguard.policy.params import AuthStatus, SequenceParams
from callguard.policy.phrases import find_phrase
from callguard.schema import Finding


def detect(ctx: CallContext, rule: PolicyRule, params: SequenceParams) -> list[Finding]:
    """Report the first account fact the agent discloses while identity is in a forbidden state.

    Only the first breach is reported: the facts that follow it are the same mistake. If identity
    cannot be established at all, the disclosure is reported as unchecked instead.
    """
    view = ctx.turn
    if view is None or not view.is_agent or rule.id in ctx.state.reported:
        return []
    auth = ctx.state.auth
    revealed = _revealed(view, params) if auth in params.forbidden_states else None
    if revealed is None:
        return []
    if auth is not AuthStatus.THIRD_PARTY and not ctx.can_verify:
        return [degraded(view, "identity cannot be verified", rule=rule.id)]
    what, span = revealed
    details = {"identity": auth.value, "disclosed": what}
    return [finding(rule, "sequence", view, span, details=details)]


def _revealed(view: TurnView, params: SequenceParams) -> tuple[str, tuple[int, int]] | None:
    """Return the first protected fact or phrase and its original span."""
    for disclosure in view.disclosures:
        if disclosure.kinds <= set(params.disclosures):
            what = " or ".join(sorted(kind.value for kind in disclosure.kinds))
            return what, (disclosure.start, disclosure.end)
    for phrase in params.phrases:
        if span := find_phrase(view.text.numeric.text, phrase):
            return "loan status", view.text.numeric.to_original(*span)
    return None
