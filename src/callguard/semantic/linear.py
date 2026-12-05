"""Model M1: logistic regression on hashed character n-grams, scored with numpy.

Trained with scikit-learn offline (``training/train_semantic.py``) and exported as ``.npz``. Runtime
needs only numpy.
"""

from pathlib import Path

import numpy as np
import numpy.typing as npt

from callguard.semantic.features import BUCKETS, featurize


class LinearScorer:
    """One-vs-rest linear scores: one raw score (log-odds) per class.

    Only buckets with a weight are kept (about a fifth of them), so each worker process holds a few
    megabytes instead of a dense matrix. Dropped weights are exactly zero, so scores do not change.
    """

    def __init__(self, path: Path) -> None:
        """Load weights ``(classes, BUCKETS)``, biases and class names from an ``.npz`` file."""
        with np.load(path, allow_pickle=False) as data:
            self.classes: tuple[str, ...] = tuple(str(c) for c in data["classes"])
            weights = data["weights"]
            self.bias: npt.NDArray[np.float64] = data["bias"].astype(np.float64)
        if weights.shape != (len(self.classes), BUCKETS):
            raise ValueError(f"{path.name}: weights do not match the feature space")
        self.columns: npt.NDArray[np.int64] = np.flatnonzero((weights != 0).any(axis=0))
        self.weights: npt.NDArray[np.float64] = weights[:, self.columns].astype(np.float64)

    def scores(self, agent: str, customer: str) -> npt.NDArray[np.float64]:
        """Return the raw score of every class for cleaned agent and customer text."""
        indices, values = featurize(agent, customer)
        positions = np.searchsorted(self.columns, indices)
        positions = np.minimum(positions, len(self.columns) - 1)
        known = self.columns[positions] == indices
        raw = self.weights[:, positions[known]] @ values[known].astype(np.float64)
        result: npt.NDArray[np.float64] = raw + self.bias
        return result
