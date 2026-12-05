"""Verdict function, streaming engine and fail-closed behaviour.

Properties that must hold for every call are in tests/invariants.
"""

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.engine.state import CallContext
from callguard.engine.streaming import StreamingAuditor
from callguard.engine.verdict import decide
from callguard.extract.pii import find_pii
from callguard.normalize import normalize
from callguard.policy.registry import DETECTORS
from callguard.schema import CallRecord, Event, Finding, Severity, Turn, VerdictLevel
from support.findings import FINDINGS, make_finding
from support.fixtures import POLICIES

THRESHOLDS = POLICIES.thresholds
# Probabilities in each region of the shipped thresholds, so the table holds whatever dev chose.
ABOVE_BLOCK = (THRESHOLDS.block_threshold + 1) / 2
BETWEEN = (THRESHOLDS.review_threshold + THRESHOLDS.block_threshold) / 2
BELOW_REVIEW = THRESHOLDS.review_threshold / 2


@pytest.mark.parametrize(
    ("findings", "degraded", "expected"),
    [
        ([], False, "PASS"),
        ([], True, "REVIEW"),
        ([make_finding(Severity.CRITICAL)], False, "BLOCK"),
        ([make_finding(Severity.CRITICAL, ABOVE_BLOCK, deterministic=False)], False, "BLOCK"),
        ([make_finding(Severity.CRITICAL, BETWEEN, deterministic=False)], False, "REVIEW"),
        ([make_finding(Severity.CRITICAL, BELOW_REVIEW, deterministic=False)], False, "PASS"),
        ([make_finding(Severity.HIGH)], False, "REVIEW"),
        ([make_finding(Severity.MEDIUM)], False, "PASS"),
        ([make_finding(Severity.MEDIUM)] * 2, False, "REVIEW"),
        ([make_finding(Severity.LOW)] * 9, False, "PASS"),
    ],
)
def test_verdict_table(findings: list[Finding], degraded: bool, expected: str) -> None:
    assert decide(findings, THRESHOLDS, degraded=degraded)[0] == expected


@given(FINDINGS, st.randoms())
def test_order_of_findings_does_not_matter(findings: list[Finding], random: Any) -> None:
    shuffled = random.sample(findings, len(findings))

    assert decide(shuffled, THRESHOLDS, degraded=False) == decide(
        findings, THRESHOLDS, degraded=False
    )


def make_call(*turns: str, **changes: Any) -> CallRecord:
    """Build a verified support call from ``A: text`` / ``C: text`` lines."""
    speakers = {"A": "agent", "C": "customer"}
    record = {
        "call_id": "E-1",
        "campaign": "support",
        "started_at": "2026-12-04T11:00:00+05:30",
        "events": [{"type": "auth_verified", "at_turn": 0}],
        "customer": {"loan": {"interest_rate_pct": 14.0, "emi_inr": 12499}},
        "turns": [{"speaker": speakers[line[0]], "text": line[3:]} for line in turns],
    }
    return CallRecord.model_validate(record | changes)


def test_verdict_names_what_produced_it() -> None:
    verdict = audit_call(make_call("A: aapka rate 8% hai"), POLICIES, DETECTORS)

    assert verdict.verdict is VerdictLevel.BLOCK
    assert verdict.policy_pack_sha == POLICIES.sha256
    assert verdict.model_sha
    assert verdict.engine_version
    assert not verdict.degraded


def test_detector_failure_is_reported_without_quoting_the_call() -> None:
    def broken(ctx: CallContext, rule: Any, params: Any) -> list[Finding]:
        raise ValueError(ctx.turn.turn.text if ctx.turn else "start")

    detectors = {**DETECTORS, "solicitation": broken}
    verdict = audit_call(make_call("A: secret words"), POLICIES, detectors)

    assert verdict.degraded
    assert verdict.verdict is VerdictLevel.REVIEW
    assert "secret words" not in verdict.model_dump_json()
    assert any(f.details.get("error") == "ValueError" for f in verdict.findings)


def test_failure_of_one_detector_does_not_stop_the_others() -> None:
    def broken(ctx: CallContext, rule: Any, params: Any) -> list[Finding]:
        raise RuntimeError

    detectors = {**DETECTORS, "solicitation": broken}
    verdict = audit_call(make_call("A: aapka rate 8% hai"), POLICIES, detectors)

    assert verdict.verdict is VerdictLevel.BLOCK


def test_missing_detector_means_review() -> None:
    detectors = {k: v for k, v in DETECTORS.items() if k != "solicitation"}
    verdict = audit_call(make_call("A: namaste"), POLICIES, detectors)

    assert (verdict.verdict, verdict.degraded) == (VerdictLevel.REVIEW, True)


def test_renumbered_turns_mean_review() -> None:
    turns = [{"idx": 3, "speaker": "agent", "text": "a"}, {"idx": 3, "speaker": "agent"}]
    verdict = audit_call(make_call(turns=turns), POLICIES, DETECTORS)

    assert verdict.verdict is VerdictLevel.REVIEW


def test_same_missing_data_is_reported_once() -> None:
    call = make_call("A: EMI 12499 hai", "A: EMI 12499 hai", "A: EMI 12499 hai", customer=None)
    verdict = audit_call(call, POLICIES, DETECTORS)

    assert [f.rule_id for f in verdict.findings] == ["SYS-DEGRADED"]


@pytest.mark.parametrize("turns", [(), ("C: hello", "C: hello?")])
def test_calls_without_the_agent_pass(turns: tuple[str, ...]) -> None:
    verdict = audit_call(make_call(*turns, campaign="collections"), POLICIES, DETECTORS)

    assert verdict.verdict is VerdictLevel.PASS


def test_labels_are_hidden_from_detectors() -> None:
    seen: list[CallRecord] = []

    def spy(ctx: CallContext, rule: Any, params: Any) -> list[Finding]:
        seen.append(ctx.call)
        return []

    labels = [{"rule_id": "SAFE-PII-002", "turn_idx": 0, "severity": "CRITICAL"}]
    call = make_call("A: hi", "A: later", labels=labels, expected_verdict="BLOCK")
    audit_call(call, POLICIES, {**DETECTORS, "solicitation": spy})

    assert seen
    assert all(c.labels is None and c.expected_verdict is None and not c.turns for c in seen)


def test_events_can_arrive_during_a_live_call() -> None:
    call = make_call(events=None, customer={"verification": {"dob": "1994-03-17"}, "loan": {}})
    auditor = StreamingAuditor(call, POLICIES, DETECTORS)
    auditor.on_turn(Turn(idx=0, speaker="agent", text="namaste"))
    auditor.add_event(Event(type="auth_verified", at_turn=1))
    auditor.on_turn(Turn(idx=1, speaker="agent", text="loan number 55102 ke baare mein"))

    assert auditor.findings == ()


def test_wrong_use_of_the_stream_is_an_error() -> None:
    auditor = StreamingAuditor(make_call(), POLICIES, DETECTORS)
    auditor.on_turn(Turn(idx=1, speaker="agent", text="a"))
    with pytest.raises(ValueError, match="increasing"):
        auditor.on_turn(Turn(idx=1, speaker="agent", text="b"))
    verdict = auditor.finalize()
    assert auditor.finalize() is verdict
    with pytest.raises(RuntimeError, match="finalized"):
        auditor.on_turn(Turn(idx=2, speaker="agent", text="c"))


def test_findings_carry_no_identifiers() -> None:
    call = make_call(
        "A: aadhaar 234123412346, PAN ABCPE1234F, rate 8% hai, call 98765 43210",
        "A: OTP bata dijiye, card 4111 1111 1111 1111",
    )
    verdict = audit_call(call, POLICIES, DETECTORS)

    assert len(verdict.findings) >= 4
    for finding in verdict.findings:
        assert find_pii(normalize(finding.evidence)) == []
        assert find_pii(normalize(str(finding.details))) == []
