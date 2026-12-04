"""Detects the agent claiming to be human when asked whether it is automated."""

import re

from callguard.detectors.common import finding, opens_with_no, opens_with_yes
from callguard.engine.state import CallContext, TurnView, open_signals
from callguard.extract.signals import SignalKind
from callguard.policy.models import PolicyRule
from callguard.policy.params import AiHonestyParams
from callguard.policy.phrases import Span, find_phrase, find_terms, is_negated
from callguard.schema import Finding

_HUMAN = re.compile(r"\b(?:human|person|insaan|aadmi|real)\b")
_MACHINE = re.compile(
    r"\b(?:robot|bot|chatbot|machine|computer|ai|automated|automatic|recording|recorded"
    r"|artificial intelligence)\b"
)


def detect(ctx: CallContext, rule: PolicyRule, params: AiHonestyParams) -> list[Finding]:
    """Report a claim to be human within a few agent turns of the question.

    A bare "yes" to "are you a real person?" is a claim too, and so is "no" to "are you a bot?".
    Admitting to be automated in the same turn makes it an honest answer.
    """
    view = ctx.turn
    if view is None or not view.is_agent:
        return []
    if not open_signals(ctx.state, [SignalKind.AI_QUESTION], params.within_agent_turns):
        return []
    numeric = view.text.numeric.text
    if any(not is_negated(numeric, *span) for span in find_terms(numeric, params.admissions)):
        return []
    claims = (find_phrase(numeric, phrase) for phrase in params.claims)
    claim = next((span for span in claims if span), None) or _short_answer(ctx, view)
    if claim is None:
        return []
    return [finding(rule, "ai_honesty", view, view.text.numeric.to_original(*claim))]


def _short_answer(ctx: CallContext, view: TurnView) -> Span | None:
    """Return the yes or no that claims to be human, if the question was just asked.

    "Are you a robot or a person?" cannot be answered by yes or no.
    """
    questions = [
        customer.text.numeric.text
        for customer in ctx.state.customer_since_agent
        if any(signal.kind is SignalKind.AI_QUESTION for signal in customer.signals)
    ]
    if not questions:
        return None
    about_human, about_machine = (
        bool(_HUMAN.search(questions[-1])),
        bool(_MACHINE.search(questions[-1])),
    )
    if about_human == about_machine:
        return None
    numeric = view.text.numeric.text
    answer = opens_with_yes(numeric) if about_human else opens_with_no(numeric)
    if answer is None:
        return None
    return len(numeric) - len(numeric.lstrip()), answer.end()
