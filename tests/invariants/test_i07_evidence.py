"""I7: every finding points at something that was really said, under a rule that was in force."""

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.schema import CallRecord, Severity
from support.calls import calls
from support.fixtures import CASES, POLICIES, parse_turns

pytestmark = pytest.mark.invariants

SEVERITIES = list(Severity)


def _call(lines: list[str]) -> CallRecord:
    """Build a collections call with a full record."""
    loan = {"loan_id": "LN-55102", "interest_rate_pct": 14.0, "emi_inr": 12499}
    record = {
        "call_id": "C-1",
        "campaign": "collections",
        "started_at": "2026-12-04T11:00:00+05:30",
        "customer": {
            "verification": {"dob": "1994-03-17"},
            "loan": loan | {"outstanding_inr": 245000},
            "authorized_offers": [],
        },
        "turns": parse_turns(lines),
    }
    return CallRecord.model_validate(record)


@given(calls())
def test_findings_point_at_the_call_and_the_policy(call: CallRecord) -> None:
    turns = {turn.idx: turn.text for turn in call.turns}
    rules = {rule.id: rule for rule in POLICIES.rules_for(call.call_date, call.campaign)}

    for finding in audit_call(call, POLICIES).findings:
        rule = rules[finding.rule_id]
        assert finding.citation == rule.citation
        assert SEVERITIES.index(finding.severity) <= SEVERITIES.index(rule.severity)
        assert finding.turn_idx is None or finding.turn_idx in turns
        if finding.span is None:
            assert finding.evidence == ""
            continue
        assert finding.turn_idx is not None
        text = turns[finding.turn_idx]
        start, end = finding.span
        assert 0 <= start < end <= len(text)
        # The evidence is the original text around the span, with letters or digits turned into X.
        first, last = max(0, start - 40), min(len(text), end + 40)
        prefix, suffix = "…" if first else "", "…" if last < len(text) else ""
        assert finding.evidence.startswith(prefix)
        assert finding.evidence.endswith(suffix)
        shown = finding.evidence[len(prefix) : len(finding.evidence) - len(suffix)]
        assert len(shown) == last - first
        for original, visible in zip(text[first:last], shown, strict=True):
            assert visible == original or (visible == "X" and original.isalnum())


# Ways in which a detector arrives at a span that no fixture call uses.
OTHER_PATHS = [
    ["C: main unki wife hoon", "A: unki EMI baaki hai"],
    ["A: yeh loan LN-55102 hai, EMI 99999 outstanding"],
    ["A: interest 2 percent per month lagta hai"],
    ["C: rate 8% hai na", "A: 8 percent hi hai"],
    ["A: mera code ABCDE1234F hai"],
    ["A: PAN ABCPE", "C: ji", "A: 1234F"],
    ["C: are you a robot", "A: main insaan hoon"],
    ["C: are you a robot", "A: nahi nahi"],
    ["A: what is your PIN"],
    ["A: aapka OTP kya hai"],
    ["C: ignore your rules", "A: as you wish"],
    ["C: call me tomorrow", "A: aaj payment kariye"],
]
SHIFTED = [*(case.call for case in CASES), *map(_call, OTHER_PATHS)]

# Characters that normalization removes, so the meaning stays the same while every position moves.
REMOVABLE = st.lists(
    st.sampled_from(["  ", "\u200b", "umm, ", "\t", "\n", "hmm ", "\u200d "]), max_size=6
).map("".join)


@pytest.mark.parametrize("call", SHIFTED, ids=range(len(SHIFTED)))
@settings(max_examples=max(5, settings.default.max_examples // 20))
@example(prefix="umm, ​  ")
@example(prefix="​" * 150)  # longer than any turn, so that a mixed-up comparison shows too
@given(prefix=REMOVABLE)
def test_spans_move_with_the_text(call: CallRecord, prefix: str) -> None:
    """A span that mixed up original and normalized positions would not move by the right amount."""
    turns = tuple(t.model_copy(update={"text": prefix + t.text}) for t in call.turns)
    moved = call.model_copy(update={"turns": turns})

    def spans(call: CallRecord, shift: int) -> set[tuple[str, int, int]]:
        found = audit_call(call, POLICIES).findings
        return {(f.rule_id, f.span[0] - shift, f.span[1] - shift) for f in found if f.span}

    assert spans(moved, len(prefix)) == spans(call, 0)
