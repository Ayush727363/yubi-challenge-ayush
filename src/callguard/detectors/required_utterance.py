"""Detects a mandatory statement that is missing or made too late."""

from callguard.detectors.common import finding
from callguard.engine.state import CallContext, Phase
from callguard.policy.models import PolicyRule
from callguard.policy.params import RequiredUtteranceParams
from callguard.policy.phrases import find_phrase
from callguard.schema import Finding


def detect(ctx: CallContext, rule: PolicyRule, params: RequiredUtteranceParams) -> list[Finding]:
    """Report the rule at the moment its deadline passes.

    A statement due early fails for good once the deadline is missed; saying it later does not help.
    A call that ends before the deadline has not missed it. A statement due by the end of the call
    can only be judged there.
    """
    state = ctx.state
    if rule.id in state.fulfilled or rule.id in state.reported:
        return []
    if params.within_agent_turns is None:
        is_due = params.only_if is None or rule.id in state.triggered
        return [finding(rule, "required_utterance")] if ctx.phase is Phase.END and is_due else []
    view = ctx.turn
    if view is None or not view.is_agent or state.agent_turns >= params.within_agent_turns:
        return []
    said = find_phrase(view.text.numeric.text, params.utterance)
    if params.before_disclosure and view.disclosures:
        first = view.disclosures[0]
        if said is None or view.text.numeric.to_original(*said)[0] > first.start:
            details = {"missed": "account details came first"}
            span = (first.start, first.end)
            return [finding(rule, "required_utterance", view, span, details=details)]
    if said is None and state.agent_turns + 1 == params.within_agent_turns:
        details = {"missed": f"not said by agent turn {params.within_agent_turns}"}
        return [finding(rule, "required_utterance", view, details=details)]
    return []
