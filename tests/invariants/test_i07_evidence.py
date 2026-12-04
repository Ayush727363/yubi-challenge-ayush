"""I7: every finding points at something that was really said, under a rule that was in force."""

import pytest
from hypothesis import given

from callguard.engine.auditor import audit_call
from callguard.schema import CallRecord, Severity
from support.calls import calls
from support.fixtures import POLICIES

pytestmark = pytest.mark.invariants

SEVERITIES = list(Severity)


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
