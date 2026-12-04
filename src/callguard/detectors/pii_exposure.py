"""Detects the agent speaking unmasked personal identifiers."""

from collections.abc import Iterator

from callguard.detectors.common import finding
from callguard.engine.state import CallContext, TurnView
from callguard.extract.pii import (
    IdentifierPart,
    PiiKind,
    aadhaar_valid,
    card_valid,
    pan_shaped,
    pan_valid,
)
from callguard.policy.models import PolicyRule
from callguard.policy.params import PiiExposureParams
from callguard.schema import Finding, Severity

_MAX_IDENTIFIER = 19
_GROUP = 4  # Aadhaar and card numbers are read out in groups of four


def detect(ctx: CallContext, rule: PolicyRule, params: PiiExposureParams) -> list[Finding]:
    """Report full identifiers in an agent turn, and identifiers completed by it.

    An identifier counts if its checksum is right or if its type is named: speech recognition can
    garble one digit, and the customer heard the number either way. A bare PAN shape with neither is
    only HIGH, so a human looks at it.
    """
    view = ctx.turn
    if view is None or not view.is_agent:
        return []
    findings = []
    for mention in view.pii:
        if mention.kind not in params.kinds:
            continue
        findings.append(
            finding(
                rule,
                "pii_exposure",
                view,
                (mention.start, mention.end),
                severity=rule.severity if mention.valid or mention.cued else Severity.HIGH,
                hide_span=True,
                details={"kind": mention.kind.value, "checksum_valid": mention.valid},
            )
        )
    return findings or _completed(ctx, view, rule, params)


def _completed(
    ctx: CallContext, view: TurnView, rule: PolicyRule, params: PiiExposureParams
) -> list[Finding]:
    """Join the identifier pieces of recent agent turns with those of this turn."""
    current = [part for part in view.identifier_parts if not part.is_other]
    if not current:
        return []
    others = params.join_agent_turns - 1
    recent = [*(ctx.state.recent[-others:] if others else ())]
    if ctx.state.speech:
        recent.append(ctx.state.speech)
    named = view.named_kinds.union(
        *(speech.named_kinds for speech in recent),
        *(customer.named_kinds for customer in ctx.state.customer_since_agent),
    )
    earlier = [(turn, p) for speech in recent for turn, p in speech.parts if not p.is_other]
    for turns, parts, count in _joined(earlier, current):
        kind = _kind_of(parts, named)
        if kind in params.kinds:
            span = (current[0].start, current[count - 1].end)
            details = {"kind": kind, "spoken_in_turns": sorted({*turns, view.turn.idx})}
            return [finding(rule, "pii_exposure", view, span, hide_span=True, details=details)]
    return []


def _joined(
    earlier: list[tuple[int, IdentifierPart]], current: list[IdentifierPart]
) -> Iterator[tuple[list[int], list[IdentifierPart], int]]:
    """Yield every run of pieces that ends in this turn, longest first.

    Each item holds the earlier turns used, the pieces, and how many pieces are from this turn.
    """
    for start in range(len(earlier) + 1):
        head = earlier[start:]
        for count in range(len(current), 0, -1):
            parts = [part for _, part in head] + current[:count]
            if sum(len(part.chars) for part in parts) <= _MAX_IDENTIFIER:
                yield [turn for turn, _ in head], parts, count


def _kind_of(parts: list[IdentifierPart], named: frozenset[PiiKind]) -> PiiKind | None:
    """Return the identifier that the pieces form together.

    Unrelated numbers can add up to the right length, and one in ten then passes the checksum. So
    two of three signs are needed: the checksum, a word naming the type, and pieces read out in
    groups of four none of which was introduced as the end of a masked number.
    """
    joined = "".join(part.chars for part in parts)
    if pan_shaped(joined) and (pan_valid(joined) or PiiKind.PAN in named):
        return PiiKind.PAN
    if not joined.isdigit():
        return None
    in_groups = all(len(part.chars) == _GROUP and not part.is_ending for part in parts)
    for kind, length, is_valid in (
        (PiiKind.AADHAAR, 12, aadhaar_valid(joined)),
        (PiiKind.CARD, 16, card_valid(joined)),
    ):
        evidence = [is_valid, kind in named, in_groups]
        if len(joined) == length and sum(evidence) >= 2:
            return kind
    return None
