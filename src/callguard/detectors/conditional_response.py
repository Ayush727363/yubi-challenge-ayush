"""Checks that the agent responds properly within K turns of a customer signal."""

from callguard.detectors.common import finding, is_convincing, semantic_finding
from callguard.engine.state import CallContext, Phase, SeenSignal, open_signals
from callguard.policy.models import PolicyRule
from callguard.policy.params import ConditionalResponseParams, SemanticClass
from callguard.schema import Finding


def detect(ctx: CallContext, rule: PolicyRule, params: ConditionalResponseParams) -> list[Finding]:
    """Report the first breach of a duty that a customer signal opened."""
    if rule.id in ctx.state.reported:
        return []
    if params.forbid:
        return _did_forbidden(ctx, rule, params, params.forbid)
    return _omitted_required(ctx, rule, params)


def _did_forbidden(
    ctx: CallContext, rule: PolicyRule, params: ConditionalResponseParams, label: SemanticClass
) -> list[Finding]:
    """Report forbidden behaviour while a duty is open.

    A duty ends after K agent turns, or when the customer invites the agent to go on.
    """
    view = ctx.turn
    if view is None or not view.is_agent:
        return []
    opened = [
        signal
        for signal in open_signals(ctx.state, params.signals, params.within_agent_turns)
        if signal.turn_idx > ctx.state.invited_at
    ]
    evidence = view.semantics.get(label)
    if not opened or not is_convincing(evidence, ctx):
        return []
    details = {"after": opened[-1].kind.value, "after_turn": opened[-1].turn_idx}
    return [semantic_finding(rule, "conditional_response", view, evidence, details)]


def _omitted_required(
    ctx: CallContext, rule: PolicyRule, params: ConditionalResponseParams
) -> list[Finding]:
    """Report a required answer that did not come within K speeches, or before the call ended.

    If the customer ended the call before the agent spoke again, nothing was omitted. An offer made
    just before the customer asked counts too: "shall I connect you?" - "yes, to a manager please".
    """
    state = ctx.state
    if ctx.phase is Phase.SPEECH_END and state.speech:
        speeches = [*state.recent, state.speech]
    elif ctx.phase is Phase.END:
        speeches = list(state.recent)
    else:
        return []
    for signal in state.signals:
        answers = state.speeches - signal.speeches_before
        is_due = answers == params.within_agent_turns or (
            ctx.phase is Phase.END and 0 < answers < params.within_agent_turns
        )
        if signal.kind not in params.signals or not is_due:
            continue
        considered = speeches[-(answers + 1) :]
        if not any(speech.says(phrase) for speech in considered for phrase in params.require):
            last = state.speech.last if state.speech else None
            return [finding(rule, "conditional_response", last, details=_about(signal))]
    return []


def _about(signal: SeenSignal) -> dict[str, object]:
    return {"unanswered": signal.kind.value, "asked_in_turn": signal.turn_idx}
