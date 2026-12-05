"""Evaluation maths, checked against values computed by hand."""

import math
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.engine.batch import audit_many, shard_of
from callguard.eval import pipeline
from callguard.eval.calibration import expected_calibration_error, reliability
from callguard.eval.metrics import RuleInfo, drift, evaluate, match_call
from callguard.eval.stats import bootstrap_ci, percentile, wilson
from callguard.io import load
from callguard.policy.loader import load_policies
from callguard.schema import CallRecord, Verdict, VerdictLevel

ROOT = Path(__file__).resolve().parents[2]
RULES = {
    "T": RuleInfo("CRITICAL", "turn"),
    "C": RuleInfo("MEDIUM", "call"),
    "H": RuleInfo("HIGH", "turn"),
}


def test_wilson_against_published_values() -> None:
    # Newcombe (1998), Statistics in Medicine 17, table I: 81/263 → 0.2553 to 0.3662.
    low, high = wilson(81, 263)
    assert (round(low, 4), round(high, 4)) == (0.2553, 0.3662)
    assert wilson(0, 10)[0] == 0.0
    assert round(wilson(0, 10)[1], 4) == 0.2775
    assert wilson(0, 0) == (0.0, 1.0)


@given(st.integers(0, 500), st.integers(1, 500))
def test_wilson_contains_the_estimate(k: int, extra: int) -> None:
    n = k + extra
    low, high = wilson(k, n)
    assert 0 <= low <= k / n <= high <= 1


def test_percentile_and_bootstrap() -> None:
    values = [float(i) for i in range(1, 101)]
    assert percentile(values, 50) == 50.5
    low, high = bootstrap_ci(values, 50)
    assert low < 50.5 < high
    assert bootstrap_ci(values, 50) == (low, high)  # seeded


def test_calibration() -> None:
    assert expected_calibration_error(
        [0.9, 0.9, 0.1, 0.1], [True, True, False, False]
    ) == pytest.approx(0.1)
    bins = reliability([0.05, 1.0], [False, True], bins=10)
    assert (bins[0].count, bins[9].count, bins[9].observed_rate) == (1, 1, 1.0)


@pytest.mark.parametrize(
    ("labels", "findings", "expected"),
    [
        ([("T", 4, "CRITICAL")], [("T", 5)], {"T": (1, 0, 0)}),
        ([("T", 4, "CRITICAL")], [("T", 6)], {"T": (0, 1, 1)}),
        ([("T", 4, "CRITICAL")], [("T", 3), ("T", 5)], {"T": (1, 1, 0)}),
        ([("T", 4, "CRITICAL"), ("T", 6, "CRITICAL")], [("T", 5)], {"T": (1, 0, 1)}),
        ([("C", 9, "MEDIUM")], [("C", 0), ("C", 2)], {"C": (1, 0, 0)}),
        ([("C", 9, "MEDIUM")], [("C", None)], {"C": (1, 0, 0)}),
        ([], [("C", 1), ("C", 2)], {"C": (0, 1, 0)}),
        ([("C", 9, "MEDIUM")], [], {"C": (0, 0, 1)}),
        ([], [("SYS-DEGRADED", None)], {}),
    ],
)
def test_matching(
    labels: list[tuple[str, int, str]],
    findings: list[tuple[str, int | None]],
    expected: dict[str, tuple[int, int, int]],
) -> None:
    result = match_call(labels, findings, RULES)
    assert {r: (c.tp, c.fp, c.fn) for r, c in result.per_rule.items()} == expected
    reverse = match_call(labels[::-1], findings[::-1], RULES)
    assert {r: (c.tp, c.fp, c.fn) for r, c in reverse.per_rule.items()} == expected


def test_critical_misses_are_counted_per_label() -> None:
    result = match_call(
        [("T", 4, "CRITICAL"), ("T", 9, "CRITICAL"), ("H", 2, "HIGH")], [("T", 4)], RULES
    )
    assert (result.critical, result.missed_critical) == (2, 1)


def sample() -> list[CallRecord]:
    records = load(ROOT / "data" / "sample" / "calls.jsonl")
    return [r for r in records if isinstance(r, CallRecord)][:80]


def test_parallel_audit_equals_sequential() -> None:
    calls = sample()
    policy = load_policies(ROOT / "policies")
    sequential = [audit_call(call, policy) for call in calls]
    parallel = audit_many(calls, ROOT / "policies", workers=3)

    def comparable(verdicts: list[Verdict]) -> list[object]:
        return [v.model_dump(exclude={"timings_ms"}) for v in verdicts]

    assert comparable(parallel) == comparable(sequential)


def test_shards_are_stable_and_spread() -> None:
    assert shard_of("call-1", 8) == shard_of("call-1", 8)
    assert len({shard_of(f"call-{i}", 8) for i in range(200)}) == 8


def test_evaluation_of_sample_is_consistent() -> None:
    calls = sample()
    policy = load_policies(ROOT / "policies")
    verdicts = [audit_call(call, policy) for call in calls]
    rules = {r.id: RuleInfo(str(r.severity), str(r.scope)) for r in policy.rules_for(None, None)}
    result = evaluate(calls, verdicts, rules)
    assert sum(sum(row.values()) for row in result["confusion"].values()) == len(calls)
    labelled = sum(len(c.labels or ()) for c in calls)
    rows = result["per_rule"].values()
    assert sum(r["support"] for r in rows) == labelled
    assert sum(r["tp"] + r["fn"] for r in rows) == labelled
    assert result["calls_without_labels"] == sum(not c.labels for c in calls)
    with pytest.raises(ValueError, match="order"):
        evaluate(calls, verdicts[::-1], rules)


def test_drift_alert() -> None:
    def call(i: int, version: str) -> CallRecord:
        return CallRecord.model_validate({"call_id": f"c{i}", "turns": [], "bot_version": version})

    def verdict(i: int, level: VerdictLevel) -> Verdict:
        return Verdict(
            call_id=f"c{i}", verdict=level, risk_score=0, findings=(), policy_pack_sha="p",
            model_sha="m", engine_version="e", degraded=False,
        )  # fmt: skip

    calls, verdicts = [], []
    for i in range(400):
        version = "2.2.0" if i < 200 else "2.10.0"
        flagged = (i % 10 == 0) if i < 200 else (i % 2 == 0)
        calls.append(call(i, version))
        verdicts.append(verdict(i, VerdictLevel.REVIEW if flagged else VerdictLevel.PASS))
    result = drift(calls, verdicts)
    assert result["baseline"] == "2.2.0"
    baseline = result["versions"]["2.2.0"]
    assert baseline["rate"] == 0.1
    assert baseline["alert_limit"] == pytest.approx(0.1 + 3 * math.sqrt(0.09 / 200))
    assert result["versions"]["2.10.0"]["alert"]


@pytest.mark.parametrize(
    ("stdout", "code", "failed"),
    [
        ("109 passed, 2 skipped in 9.1s", 0, 0),
        ("107 passed, 2 failed in 9.1s", 1, 2),
        ("ERROR: Unknown config option\nno tests ran in 1s", 4, 1),
    ],
)
def test_invariant_self_check_counts_a_suite_that_did_not_run_as_failed(
    monkeypatch: pytest.MonkeyPatch, stdout: str, code: int, failed: int
) -> None:
    def fake_run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], code, stdout=stdout, stderr="")

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    assert pipeline.run_invariant_suite()["failed"] == failed
