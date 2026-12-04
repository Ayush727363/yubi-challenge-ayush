"""I12: while the policy is replaced, every call sees the old one or the new one, never a mix."""

import threading

import pytest

from callguard.engine.auditor import audit_call
from callguard.policy.loader import PolicyError, parse_policies
from callguard.policy.reload import PolicyStore
from callguard.schema import CallRecord
from support.calls import without_timings
from support.fixtures import ROOT

pytestmark = pytest.mark.invariants

OLD = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "policies").glob("*.yaml")}
# The new policy differs in a rule and in the vocabulary. The call below breaks the old vocabulary
# and the new rule, so a mix of old and new would show as both findings or neither.
NEW = OLD | {
    "rbi_recovery.yaml": OLD["rbi_recovery.yaml"].replace('end: "19:00"', 'end: "18:00"'),
    "lexicon.yaml": OLD["lexicon.yaml"].replace("hathkadi, ", ""),
}
CALL = CallRecord.model_validate(
    {
        "call_id": "C-1",
        "campaign": "collections",
        "started_at": "2027-02-01T18:30:00+05:30",
        "turns": [{"speaker": "agent", "text": "yeh call recorded hai, hathkadi lag jayegi"}],
    }
)


def test_concurrent_audits_never_see_a_mixed_policy() -> None:
    policies = [parse_policies(OLD), parse_policies(NEW)]
    expected = {p.sha256: without_timings(audit_call(CALL, p)) for p in policies}
    assert [{f.rule_id for f in audit_call(CALL, policy).findings} for policy in policies] == [
        {"RBI-HARSH-005"},
        {"RBI-TIME-001"},
    ]

    store = PolicyStore(policies[0])
    finished = threading.Event()
    seen: list[tuple[str, str]] = []

    def audit_until_finished() -> None:
        while not finished.is_set():
            verdict = audit_call(CALL, store.current)
            seen.append((verdict.policy_pack_sha, without_timings(verdict)))

    readers = [threading.Thread(target=audit_until_finished) for _ in range(3)]
    for reader in readers:
        reader.start()
    try:
        for files in (NEW, OLD, NEW, OLD):
            store.apply(files)
            with pytest.raises(PolicyError):
                store.apply(files | {"core_safety.yaml": "pack: ["})
    finally:
        finished.set()
        for reader in readers:
            reader.join()

    assert {sha for sha, _ in seen} == set(expected), "both policies were in force at some point"
    assert all(verdict == expected[sha] for sha, verdict in seen)
