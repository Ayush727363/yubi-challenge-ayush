"""I9: the ledger chain verifies, and any tampering is detected.

Placeholder for P8: random verdicts are appended, then a random byte is changed, an entry is deleted
or two are swapped, and ``ledger verify`` must notice each of them.
"""

import pytest

pytestmark = [pytest.mark.invariants, pytest.mark.skip(reason="implemented in P8")]


def test_tampering_with_the_ledger_is_detected() -> None:
    raise NotImplementedError
