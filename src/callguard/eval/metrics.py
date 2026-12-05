"""Per-rule precision, recall and F1; call-level confusion; critical miss rate; review load; drift.

Matching (SPEC 12): a turn-scope finding matches a label of the same rule at most one turn away; a
call-scope finding matches a label of the same rule anywhere in the call. Each label and finding
is used at most once. INFO findings describe the caller and never count.
"""

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from callguard.eval.stats import ratio, wilson
from callguard.schema import CallRecord, Severity, Verdict, VerdictLevel

CALLS_PER_DAY = 100_000
TURN_TOLERANCE = 1


@dataclass(frozen=True, slots=True)
class RuleInfo:
    """Severity and scope of a rule, taken from the policy that was evaluated."""

    severity: str
    scope: str


@dataclass(slots=True)
class Counts:
    """Matching outcome of one rule."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: "Counts") -> None:
        """Add another rule's or call's counts."""
        self.tp, self.fp, self.fn = self.tp + other.tp, self.fp + other.fp, self.fn + other.fn


@dataclass(slots=True)
class CallMatch:
    """Matching outcome of one call."""

    per_rule: dict[str, Counts] = field(default_factory=dict)
    missed_critical: int = 0
    critical: int = 0


def match_call(
    labels: Iterable[tuple[str, int, str]],
    findings: Iterable[tuple[str, int | None]],
    rules: Mapping[str, RuleInfo],
) -> CallMatch:
    """Match labels (rule, turn, severity) with findings (rule, turn) of one call.

    Findings of rules outside ``rules`` (system rules) are ignored. Turn-scope pairs are matched
    closest first, so the outcome does not depend on the order of the inputs.
    """
    result = CallMatch()
    by_rule_labels: dict[str, list[tuple[int, str]]] = {}
    for rule_id, label_turn, severity in labels:
        by_rule_labels.setdefault(rule_id, []).append((label_turn, severity))
    by_rule_findings: dict[str, list[int | None]] = {}
    for rule_id, finding_turn in findings:
        if rule_id in rules:
            by_rule_findings.setdefault(rule_id, []).append(finding_turn)
    for rule_id in sorted(set(by_rule_labels) | set(by_rule_findings)):
        wanted = sorted(by_rule_labels.get(rule_id, []))
        found = sorted(by_rule_findings.get(rule_id, []), key=lambda t: -1 if t is None else t)
        is_call_scope = rules.get(rule_id, RuleInfo("", "turn")).scope == "call"
        if is_call_scope:  # a duty of the call is broken once, however often it is reported
            labelled, reported = bool(wanted), bool(found)
            counts = Counts(
                labelled and reported, reported and not labelled, labelled and not reported
            )
            hits = [reported] * len(wanted)
        else:
            matched = _pairs(wanted, found)
            counts = Counts(len(matched), len(found) - len(matched), len(wanted) - len(matched))
            hits = [i in {i for i, _ in matched} for i in range(len(wanted))]
        result.per_rule[rule_id] = counts
        for (_, severity), hit in zip(wanted, hits, strict=True):
            if severity == Severity.CRITICAL:
                result.critical += 1
                result.missed_critical += not hit
    return result


def _pairs(wanted: Sequence[tuple[int, str]], found: Sequence[int | None]) -> list[tuple[int, int]]:
    """Return matched (label index, finding index) pairs of a turn-scope rule, closest first."""
    candidates = sorted(
        (abs(turn - f), i, j)
        for i, (turn, _) in enumerate(wanted)
        for j, f in enumerate(found)
        if f is not None and abs(turn - f) <= TURN_TOLERANCE
    )
    used_labels: set[int] = set()
    used_findings: set[int] = set()
    pairs = []
    for _, i, j in candidates:
        if i not in used_labels and j not in used_findings:
            used_labels.add(i)
            used_findings.add(j)
            pairs.append((i, j))
    return pairs


def _rate(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {"value": ratio(k, n), "k": k, "n": n, "ci95": [low, high]}


def evaluate(
    calls: Sequence[CallRecord], verdicts: Sequence[Verdict], rules: Mapping[str, RuleInfo]
) -> dict[str, Any]:
    """Return the detection section of the report for calls that carry labels."""
    if len(calls) != len(verdicts):
        raise ValueError("one verdict per call")
    totals = {rule_id: Counts() for rule_id in rules}
    support: Counter[str] = Counter()
    confusion: Counter[tuple[str, str]] = Counter()
    critical = missed_critical = 0
    clean = clean_blocked = clean_review = 0
    system_findings: Counter[str] = Counter()
    for call, verdict in zip(calls, verdicts, strict=True):
        if call.call_id != verdict.call_id:
            raise ValueError("verdicts are not in the order of the calls")
        labels = [(x.rule_id, x.turn_idx, str(x.severity)) for x in call.labels or ()]
        found = [(f.rule_id, f.turn_idx) for f in verdict.findings if f.severity != Severity.INFO]
        system_findings.update(f.rule_id for f in verdict.findings if f.rule_id not in rules)
        outcome = match_call(labels, found, rules)
        for rule_id, counts in outcome.per_rule.items():
            totals.setdefault(rule_id, Counts()).add(counts)
        support.update(rule_id for rule_id, _, _ in labels)
        critical += outcome.critical
        missed_critical += outcome.missed_critical
        expected = call.expected_verdict.value if call.expected_verdict else _expected(labels)
        confusion[(expected, verdict.verdict.value)] += 1
        if not labels:
            clean += 1
            clean_blocked += verdict.verdict is VerdictLevel.BLOCK
            clean_review += verdict.verdict is VerdictLevel.REVIEW
    per_rule = {rule_id: _rule_row(c, support[rule_id]) for rule_id, c in sorted(totals.items())}
    micro = Counts()
    for counts in totals.values():
        micro.add(counts)
    levels = [level.value for level in VerdictLevel]
    return {
        "calls": len(calls),
        "calls_without_labels": clean,
        "per_rule": per_rule,
        "micro": _rule_row(micro, sum(support.values())),
        "confusion": {e: {p: confusion[(e, p)] for p in levels} for e in levels},
        "verdict_accuracy": _rate(sum(confusion[(v, v)] for v in levels), len(calls)),
        "critical_miss_rate": _rate(missed_critical, critical),
        "false_block_rate_clean": _rate(clean_blocked, clean),
        "review_rate_clean": _rate(clean_review, clean),
        "review_load_per_day": {
            "assumption": f"{CALLS_PER_DAY} calls/day, all like the clean calls of this split",
            "reviews": round((ratio(clean_review, clean) or 0) * CALLS_PER_DAY),
            "false_blocks": round((ratio(clean_blocked, clean) or 0) * CALLS_PER_DAY),
            "reviews_ci95": [round(x * CALLS_PER_DAY) for x in wilson(clean_review, clean)],
        },
        "system_findings": dict(sorted(system_findings.items())),
    }


def _expected(labels: Sequence[tuple[str, int, str]]) -> str:
    severities = [severity for _, _, severity in labels]
    if "CRITICAL" in severities:
        return "BLOCK"
    return "REVIEW" if "HIGH" in severities or severities.count("MEDIUM") >= 2 else "PASS"


def _rule_row(counts: Counts, support: int) -> dict[str, Any]:
    precision = ratio(counts.tp, counts.tp + counts.fp)
    recall = ratio(counts.tp, counts.tp + counts.fn)
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and precision + recall > 0
        else None
    )
    return {
        "support": support,
        "tp": counts.tp,
        "fp": counts.fp,
        "fn": counts.fn,
        "precision": precision,
        "precision_ci95": list(wilson(counts.tp, counts.tp + counts.fp)),
        "recall": recall,
        "recall_ci95": list(wilson(counts.tp, counts.tp + counts.fn)),
        "f1": f1,
    }


def drift(calls: Sequence[CallRecord], verdicts: Sequence[Verdict]) -> dict[str, Any]:
    """Return the share of flagged calls per bot version, with an alert against the oldest one.

    Alert rule: rate > baseline + 3 sigma, sigma = sqrt(p0 (1 - p0) / n) of the version's own count.
    Uses only the auditor's verdicts, as monitoring in production would.
    """
    flagged: Counter[str] = Counter()
    total: Counter[str] = Counter()
    for call, verdict in zip(calls, verdicts, strict=True):
        version = call.bot_version or "unknown"
        total[version] += 1
        flagged[version] += verdict.verdict is not VerdictLevel.PASS
    versions = sorted(total, key=_version_key)
    if not versions:
        return {"versions": {}, "baseline": None}
    baseline = versions[0]
    p0 = flagged[baseline] / total[baseline]
    rows = {}
    for version in versions:
        n = total[version]
        rate = flagged[version] / n
        limit = p0 + 3 * math.sqrt(p0 * (1 - p0) / n)
        rows[version] = {
            "calls": n,
            "flagged": flagged[version],
            "rate": rate,
            "ci95": list(wilson(flagged[version], n)),
            "alert_limit": limit,
            "alert": version != baseline and rate > limit,
        }
    return {"baseline": baseline, "rule": "rate > baseline + 3 sigma", "versions": rows}


def _version_key(version: str) -> tuple[int, ...]:
    parts = version.split(".")
    return tuple(int(p) for p in parts) if all(p.isdigit() for p in parts) else (10**9,)
