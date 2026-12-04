"""I4: a deterministic CRITICAL finding always blocks, whatever else there is."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.verdict import decide
from callguard.schema import Severity, VerdictLevel
from support.findings import FINDINGS, THRESHOLDS, make_finding

pytestmark = pytest.mark.invariants


@given(FINDINGS, FINDINGS, st.floats(0, 1), st.booleans(), THRESHOLDS)
def test_deterministic_critical_blocks(before, after, confidence, degraded, thresholds) -> None:  # noqa: ANN001
    critical = make_finding(Severity.CRITICAL, confidence=confidence, deterministic=True)

    level, _ = decide([*before, critical, *after], thresholds, degraded=degraded)

    assert level is VerdictLevel.BLOCK
