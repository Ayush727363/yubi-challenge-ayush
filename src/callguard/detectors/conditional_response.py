"""Checks that the agent responds properly within K turns of a customer signal."""

from callguard.detectors.common import finding, is_convincing, semantic_finding
from callguard.engine.state import CallContext, Phase, SeenSignal, TurnView, open_signals
from callguard.policy.models import PolicyRule
from callguard.policy.params import ConditionalResponseParams, SemanticClass
from callguard.policy.phrases import find_phrase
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
    """Report a required answer that did not come within K agent turns, or before the call ended.

    If the customer ended the call before the agent spoke again, nothing was omitted. An offer made
    just before the customer asked counts too: "shall I connect you?" - "yes, to a manager please".
    """
    spoken = ctx.state.agent_turns
    recent = list(ctx.state.recent_agent)
    if ctx.turn and ctx.turn.is_agent:
        spoken, recent = spoken + 1, [*recent, ctx.turn]
    elif ctx.phase is not Phase.END:
        return []
    for signal in ctx.state.signals:
        answers = spoken - signal.agent_turns_before
        is_due = answers == params.within_agent_turns or (
            ctx.phase is Phase.END and 0 < answers < params.within_agent_turns
        )
        if signal.kind not in params.signals or not is_due:
            continue
        considered = recent[-(answers + 1) :]
        if not any(_answers(view, params) for view in considered):
            return [finding(rule, "conditional_response", ctx.turn, details=_about(signal))]
    return []


def _answers(view: TurnView, params: ConditionalResponseParams) -> bool:
    return any(find_phrase(view.text.numeric.text, phrase) for phrase in params.require)


def _about(signal: SeenSignal) -> dict[str, object]:
    return {"unanswered": signal.kind.value, "asked_in_turn": signal.turn_idx}
