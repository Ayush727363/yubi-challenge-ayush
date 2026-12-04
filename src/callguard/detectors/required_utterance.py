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
    if ctx.phase is Phase.SPEECH_END and state.speeches == params.within_agent_turns:
        details = {"missed": f"not said by agent turn {params.within_agent_turns}"}
        last = state.speech.last if state.speech else None
        return [finding(rule, "required_utterance", last, details=details)]
    view = ctx.turn
    if view is None or not view.is_agent or not view.disclosures or not params.before_disclosure:
        return []
    if state.speeches_before >= params.within_agent_turns:
        return []
    said = find_phrase(view.text.numeric.text, params.utterance)
    first = view.disclosures[0]
    if said and view.text.numeric.to_original(*said)[0] < first.start:
        return []
    details = {"missed": "account details came first"}
    return [finding(rule, "required_utterance", view, (first.start, first.end), details=details)]
