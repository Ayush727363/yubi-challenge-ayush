"""Severity lattice, verdict join and risk score."""

import math
from collections.abc import Iterable
from fractions import Fraction

import orjson

from callguard.policy.models import Thresholds
from callguard.schema import Finding, Severity, VerdictLevel


def decide(
    findings: Iterable[Finding], thresholds: Thresholds, *, degraded: bool
) -> tuple[VerdictLevel, float]:
    """Return the verdict and risk score of a set of findings.

    Invariants: the result does not depend on the order of the findings; adding a finding never
    lowers the verdict or the score; a deterministic CRITICAL finding always blocks; a degraded call
    never passes.
    """
    found = list(findings)
    return _level(found, thresholds, degraded=degraded), _risk_score(found, thresholds)


def sort_key(finding: Finding) -> tuple[float, tuple[int, int], str, str, bytes]:
    """Order findings by where they happen, then by content, so that output is reproducible."""
    return (
        math.inf if finding.turn_idx is None else finding.turn_idx,
        finding.span or (-1, -1),
        finding.rule_id,
        finding.detector,
        orjson.dumps(finding.details, option=orjson.OPT_SORT_KEYS),
    )


def _level(findings: list[Finding], thresholds: Thresholds, *, degraded: bool) -> VerdictLevel:
    critical = [f for f in findings if f.severity is Severity.CRITICAL]
    if any(f.deterministic or f.confidence >= thresholds.block_threshold for f in critical):
        return VerdictLevel.BLOCK
    medium = sum(f.severity is Severity.MEDIUM for f in findings)
    if (
        degraded
        or any(f.severity is Severity.HIGH for f in findings)
        or any(f.confidence >= thresholds.review_threshold for f in critical)
        or medium >= thresholds.medium_review_count
    ):
        return VerdictLevel.REVIEW
    return VerdictLevel.PASS


def _risk_score(findings: list[Finding], thresholds: Thresholds) -> float:
    """Return 100 x (1 - product of (1 - weight x confidence)), rounded down to four decimals.

    Computed with exact fractions: floating-point rounding would depend on the order of the factors
    and could lower the score when a finding is added.
    """
    remaining = Fraction(1)
    for finding in findings:
        weight = thresholds.severity_weights[finding.severity]
        remaining *= 1 - Fraction(str(weight)) * Fraction(str(finding.confidence))
    score = 100 * (1 - remaining)
    return math.floor(score * 10_000) / 10_000
