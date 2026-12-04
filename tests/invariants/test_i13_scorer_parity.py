"""I13: runtime scores equal the training reference.

Placeholder for P7: ``make train`` writes reference scores for fixture texts, and the numpy and ONNX
scorers must reproduce them within 1e-6.
"""

import pytest

pytestmark = [pytest.mark.invariants, pytest.mark.skip(reason="implemented in P7")]


def test_runtime_scores_equal_training_scores() -> None:
    raise NotImplementedError
