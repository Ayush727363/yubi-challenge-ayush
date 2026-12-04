"""Hypothesis strategies for findings and thresholds."""

from typing import Any

from hypothesis import strategies as st

from callguard.policy.models import Thresholds
from callguard.schema import Finding, Severity


def make_finding(
    severity: Severity = Severity.HIGH,
    confidence: float = 1.0,
    deterministic: bool = True,
    turn_idx: int = 0,
) -> Finding:
    """Build a finding with only the parts that matter for a verdict."""
    return Finding(
        rule_id="R-1",
        severity=severity,
        detector="d",
        turn_idx=turn_idx,
        span=None,
        evidence="",
        citation="c",
        confidence=confidence,
        deterministic=deterministic,
    )


def _findings(severities: list[Severity]) -> st.SearchStrategy[list[Finding]]:
    finding = st.builds(
        make_finding,
        severity=st.sampled_from(severities),
        confidence=st.floats(0, 1),
        deterministic=st.booleans(),
        turn_idx=st.integers(0, 9),
    )
    return st.lists(finding, max_size=6)


# Both lists use the same few severities. With all of them, nearly every list would hold a CRITICAL,
# and nothing would be learnt about the lower ones.
FINDING_PAIRS = st.lists(st.sampled_from(Severity), min_size=1, max_size=3, unique=True).flatmap(
    lambda severities: st.tuples(_findings(severities), _findings(severities))
)
FINDINGS = FINDING_PAIRS.map(lambda pair: pair[0] + pair[1])


def _thresholds(values: tuple[list[float], list[float], int]) -> Thresholds:
    probabilities, weights, count = values
    review, block = sorted(probabilities)
    data: dict[str, Any] = {
        "status": "provisional",
        "review_threshold": review,
        "block_threshold": block,
        "medium_review_count": count,
        "severity_weights": dict(zip(Severity, sorted(weights), strict=True)),
    }
    return Thresholds.model_validate(data)


# Any thresholds a policy could contain, not only the shipped ones.
THRESHOLDS = st.tuples(
    st.lists(st.floats(0, 1), min_size=2, max_size=2),
    st.lists(st.floats(0, 1), min_size=len(Severity), max_size=len(Severity)),
    st.integers(1, 4),
).map(_thresholds)
