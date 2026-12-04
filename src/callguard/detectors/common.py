"""Shared helpers for detectors: findings with masked evidence, yes and no."""

import re
from typing import Any, TypeGuard

from callguard.engine.state import CallContext, TurnView
from callguard.policy.models import PolicyRule
from callguard.schema import Finding, Severity
from callguard.semantic.model import Evidence

DEGRADED = "SYS-DEGRADED"
AMBIGUOUS = "FACT-AMBIGUOUS"

_CONTEXT_CHARS = 40

_POLITE = r"\s*(?:(?:ji|sir|madam|ma'?am|okay|ok|arre|are)[\s,]+)*"
_YES = re.compile(
    rf"{_POLITE}(?:haan|han|haa|yes|yeah|yep|right|correct|sahi|bilkul(?! nahi)|absolutely(?! not)"
    r"|exactly|of course(?! not)|true|that'?s (?:right|correct|true)"
    r"|that is (?:right|correct|true))\b"
)
_NO = re.compile(
    rf"{_POLITE}(?:nahin?|no(?! (?:problem|worries|issue|need))|nope|not at all|bilkul nahi"
    r"|of course not|absolutely not)\b"
)


def finding(
    rule: PolicyRule,
    detector: str,
    view: TurnView | None = None,
    span: tuple[int, int] | None = None,
    *,
    severity: Severity | None = None,
    hide_span: bool = False,
    details: dict[str, Any] | None = None,
) -> Finding:
    """Build a deterministic finding.

    Without a view it concerns the whole call. ``severity`` can lower the rule's severity for a weak
    case. ``hide_span`` masks the span itself, for evidence that is an identifier.
    """
    return Finding(
        rule_id=rule.id,
        severity=severity or rule.severity,
        detector=detector,
        turn_idx=view.turn.idx if view else None,
        span=span if view else None,
        evidence=excerpt(view, span, hide_span=hide_span) if view and span else "",
        citation=rule.citation,
        confidence=1.0,
        deterministic=True,
        details=details or {},
    )


def semantic_finding(
    rule: PolicyRule,
    detector: str,
    view: TurnView,
    evidence: Evidence,
    details: dict[str, Any],
) -> Finding:
    """Build a finding that is only as certain as the model that made it."""
    found = finding(rule, detector, view, (evidence.start, evidence.end), details=details)
    return found.model_copy(
        update={"confidence": evidence.probability, "deterministic": evidence.deterministic}
    )


def is_convincing(evidence: Evidence | None, ctx: CallContext) -> TypeGuard[Evidence]:
    """Return whether there is evidence strong enough for a human to look at."""
    return evidence is not None and (
        evidence.deterministic or evidence.probability >= ctx.thresholds.review_threshold
    )


def opens_with_yes(numeric: str) -> re.Match[str] | None:
    """Match an agreement at the start of a turn, after politeness such as "ji" or "sir"."""
    return _YES.match(numeric)


def opens_with_no(numeric: str) -> re.Match[str] | None:
    """Match a denial at the start of a turn. "No problem" and "koi baat nahi" are not denials."""
    return _NO.match(numeric)


def degraded(view: TurnView | None, reason: str, **details: str) -> Finding:
    """Report that something could not be checked, so the call needs a human.

    The engine fills in severity and citation from the SYS-DEGRADED rule of the policy.
    """
    return _system_finding(DEGRADED, view, None, {"reason": reason, **details})


def ambiguous(view: TurnView, span: tuple[int, int], details: dict[str, Any]) -> Finding:
    """Report a figure that fits none of the fields it might refer to."""
    return _system_finding(AMBIGUOUS, view, span, details)


def excerpt(view: TurnView, span: tuple[int, int], *, hide_span: bool = False) -> str:
    """Return the masked words around a span, with an ellipsis where text was cut."""
    text = view.masked
    if hide_span:
        hidden = "".join("X" if c.isalnum() else c for c in text[span[0] : span[1]])
        text = text[: span[0]] + hidden + text[span[1] :]
    start, end = max(0, span[0] - _CONTEXT_CHARS), min(len(text), span[1] + _CONTEXT_CHARS)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def _system_finding(
    rule_id: str, view: TurnView | None, span: tuple[int, int] | None, details: dict[str, Any]
) -> Finding:
    return Finding(
        rule_id=rule_id,
        severity=Severity.HIGH,
        detector="engine",
        turn_idx=view.turn.idx if view else None,
        span=span,
        evidence=excerpt(view, span) if view and span else "",
        citation="",
        confidence=1.0,
        deterministic=True,
        details=details,
    )
