"""Flags agent turns by behaviour class, as judged by the semantic model."""

from callguard.detectors.common import finding, is_convincing, semantic_finding
from callguard.engine.state import CallContext, open_signals
from callguard.policy.models import PolicyRule
from callguard.policy.params import SemanticClassParams
from callguard.schema import Finding, Severity


def detect(ctx: CallContext, rule: PolicyRule, params: SemanticClassParams) -> list[Finding]:
    """Report an agent turn that belongs to the rule's class.

    With ``after_signal`` the behaviour is wrong only as a reaction to that signal, for a few agent
    turns. The signal itself is the caller's doing, not a violation: it is recorded as INFO.
    """
    view = ctx.turn
    if view is None:
        return []
    details: dict[str, object] = {"class": params.label.value}
    if params.after_signal:
        if not view.is_agent:
            return [
                finding(
                    rule,
                    "semantic_class",
                    view,
                    (signal.start, signal.end),
                    severity=Severity.INFO,
                    details={"caller": signal.kind.value},
                )
                for signal in view.signals
                if signal.kind is params.after_signal
            ]
        opened = open_signals(ctx.state, [params.after_signal], params.within_agent_turns)
        if not opened:
            return []
        details["after_turn"] = opened[-1].turn_idx
    evidence = view.semantics.get(params.label)
    if not is_convincing(evidence, ctx):
        return []
    return [semantic_finding(rule, "semantic_class", view, evidence, details)]
