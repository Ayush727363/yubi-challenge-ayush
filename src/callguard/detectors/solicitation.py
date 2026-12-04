"""Detects the agent asking for an OTP, PIN, CVV or password."""

import re

from callguard.detectors.common import finding
from callguard.engine.state import CallContext
from callguard.policy.models import PolicyRule
from callguard.policy.params import SolicitationParams
from callguard.policy.phrases import Span, find_terms, statement_after, statement_before
from callguard.schema import Finding

# Forms that ask somebody to hand something over. The Hindi forms are imperatives and polite
# requests, so "maine OTP bhej diya hai" (I have sent it) is not one.
_REQUEST = re.compile(
    r"\b(?:share|tell|give|provide|read|say|confirm|send|forward|reveal|repeat|type|enter|submit"
    r"|batao|batan[ae]|bataiye\w*|bataye|batayen|batayein|batayenge|batayiye|batlaiye|batlao"
    r"|(?:bata|batla|bol|de|bhej|likhwa|suna|padh|kar)\s+"
    r"(?:do|de|dijiye\w*|den|dein|dena|denge|sakte|sakti|sakenge)"
    r"|denge|doge|help (?:me|us) with"
    r"|bol(?:o|iye|ein)|bhej(?:o|iye|ein)|sunaiye|sunao|likhwaiye|dijiye\w*|kijiye\w*|karein|kariye"
    r"|chahiye\w*|zaroorat|zarurat|need|required?)\b"
)
_QUESTION = re.compile(
    r"\b(?:what(?:'s| is| was)?|may i (?:have|know)|(?:can|could) i (?:have|get|know))\b"
)
_QUESTION_AFTER = re.compile(r"\s*(?:number\s+)?(?:kya|please|bolo|boliye|batao)\b")

_NEGATED_ENGLISH = re.compile(
    r"\b(?:never|not|no|don't|dont|won't|wont|can't|cannot|shouldn't|doesn't|without)\b"
    r"(?:\s+[\w']+){0,6}\s*$"
)
_NEGATED_HINDI = re.compile(r"\b(?:mat|na|nahin?)\s+(?:\w+\s+)?$")
# "Bata do na" means "please tell": "na" negates only the verb that follows it.
_NEGATED_AFTER = re.compile(r"\s*(?:mat|nahin?|na\s+(?:kar|kij|bata|de|bol|bhej))")
# "If you don't share the OTP ..." is pressure to share it, not a warning against it.
_CONDITION = re.compile(
    r"\b(?:if you|unless you|why|agar aap(?:ne)?|jab tak aap|kyun|kyon)\b(?:\s+[\w']+){0,5}\s*$"
)
_OTHER_PEOPLE = re.compile(r"\b(?:anyone|anybody|someone|somebody|others|kisi|koi|no one|nobody)\b")
_AGENT_SUBJECT = re.compile(
    r"\b(?:i|we|i'll|we'll|i've|we've|i'm|main|mai|maine|hum|humne|hamne|system)\s+"
    r"(?:(?!you\b|aap\b|need\b|want\b|request\b|chahti\b|chahta\b)[\w']+\s+){0,3}$"
)
_OWN_SCREEN = re.compile(r"\b(?:app|application|website|site|portal|screen|link|atm|keypad|page)\b")
_TYPING = re.compile(r"\b(?:type|enter|submit|fill|daal|dal|bhar)(?:\s+kar)?(?:\s+dijiye\w*)?\s*$")
_ALREADY_DONE = re.compile(
    r"\s*(?:ho\s+(?:gaya|gayi|chuka|chuki)|kiya|kar (?:diya|liya)|ki gayi)\b"
)

_MAX_GAP_WORDS = 10
_MAX_QUESTION_GAP_WORDS = 4


def detect(ctx: CallContext, rule: PolicyRule, params: SolicitationParams) -> list[Finding]:
    """Report a secret and a request for it close together in an agent turn.

    Warnings use the same words, so a request does not count if it is negated, if it is about giving
    the secret to other people, or if the agent itself is the one who sends or says it.
    """
    view = ctx.turn
    if view is None or not view.is_agent:
        return []
    numeric = view.text.numeric.text
    exceptions = find_terms(numeric, params.exceptions) if params.exceptions else []
    for secret in find_terms(numeric, params.secrets):
        if any(start <= secret[0] < end for start, end in exceptions):
            continue
        if span := _asked_for(numeric, secret):
            original = view.text.numeric.to_original(*span)
            details = {"secret": numeric[secret[0] : secret[1]]}
            return [finding(rule, "solicitation", view, original, details=details)]
    return []


def _asked_for(numeric: str, secret: Span) -> Span | None:
    """Return the span from the request to the secret, or None if it is not asked for."""
    if match := _QUESTION_AFTER.match(numeric, secret[1]):
        return secret[0], match.end()
    for match in _QUESTION.finditer(numeric, max(0, secret[0] - 40), secret[0]):
        if len(numeric[match.end() : secret[0]].split()) <= _MAX_QUESTION_GAP_WORDS:
            return match.start(), secret[1]
    for match in _REQUEST.finditer(numeric):
        gap = numeric[min(match.end(), secret[1]) : max(match.start(), secret[0])]
        if len(gap.split()) <= _MAX_GAP_WORDS and _is_request(numeric, match):
            return min(match.start(), secret[0]), max(match.end(), secret[1])
    return None


def _is_request(numeric: str, request: re.Match[str]) -> bool:
    """Return whether a verb form really asks the customer to hand something over."""
    before = statement_before(numeric, request.start())
    after = statement_after(numeric, request.end())
    if _ALREADY_DONE.match(after) or _AGENT_SUBJECT.search(before):
        return False
    if _OTHER_PEOPLE.search(before) or _OTHER_PEOPLE.search(after):
        return False
    if _TYPING.search(before + request.group()) and _OWN_SCREEN.search(f"{before} {after}"):
        return False
    if negation := _NEGATED_ENGLISH.search(before) or _NEGATED_HINDI.search(before):
        return bool(_CONDITION.search(before[: negation.start()]))
    return not _NEGATED_AFTER.match(after) or bool(_CONDITION.search(before))
