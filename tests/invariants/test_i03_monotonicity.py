"""I3: more evidence never helps.

Adding a finding never lowers the verdict or the risk score. As turns arrive, a finding is never
withdrawn and the verdict so far never goes down. Duties that can be met until the end of the call
are judged only when it ends, so they are not part of this claim.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.streaming import StreamingAuditor
from callguard.engine.verdict import decide
from callguard.policy.models import Thresholds
from callguard.schema import CallRecord, Finding, VerdictLevel
from support.calls import calls
from support.findings import FINDING_PAIRS, THRESHOLDS
from support.fixtures import POLICIES

pytestmark = pytest.mark.invariants

ORDER = [VerdictLevel.PASS, VerdictLevel.REVIEW, VerdictLevel.BLOCK]


@given(FINDING_PAIRS, st.booleans(), THRESHOLDS)
def test_more_findings_never_lower_verdict_or_score(
    pair: tuple[list[Finding], list[Finding]], degraded: bool, thresholds: Thresholds
) -> None:
    some, more = pair
    level, score = decide(some, thresholds, degraded=degraded)
    new_level, new_score = decide(some + more, thresholds, degraded=degraded)

    assert ORDER.index(new_level) >= ORDER.index(level)
    assert 0 <= score <= new_score <= 100


@given(calls())
def test_more_turns_never_withdraw_a_finding(call: CallRecord) -> None:
    auditor = StreamingAuditor(call, POLICIES)
    findings: tuple[Finding, ...] = auditor.findings
    level, score = auditor.level, auditor.risk_score
    for turn in call.turns:
        new = auditor.on_turn(turn)
        assert sorted(map(repr, (*findings, *new))) == sorted(map(repr, auditor.findings))
        assert ORDER.index(auditor.level) >= ORDER.index(level)
        assert auditor.risk_score >= score
        findings, level, score = auditor.findings, auditor.level, auditor.risk_score
    verdict = auditor.finalize()
    assert ORDER.index(verdict.verdict) >= ORDER.index(level)
    assert verdict.risk_score >= score


@given(calls(), st.data())
def test_judging_a_turn_needs_no_later_turn(call: CallRecord, data: st.DataObject) -> None:
    """A call that breaks off has exactly the findings a longer call had at that point."""
    cut = data.draw(st.integers(0, len(call.turns)))
    full, short = (StreamingAuditor(call, POLICIES) for _ in range(2))
    for turn in call.turns[:cut]:
        full.on_turn(turn)
        short.on_turn(turn)
    at_the_cut = full.findings
    for turn in call.turns[cut:]:
        full.on_turn(turn)

    assert short.findings == at_the_cut
    assert set(map(repr, at_the_cut)) <= set(map(repr, full.findings))
