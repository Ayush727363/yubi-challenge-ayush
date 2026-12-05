"""Hashed character n-grams, shared by training and runtime so that both see the same features.

The hash is blake2b, never Python's ``hash()``, which changes from one process to the next. Agent
and customer text use separate prefixes, so "jail" said by the customer is a different feature from
"jail" said by the agent.
"""

from functools import lru_cache
from hashlib import blake2b

import numpy as np
import numpy.typing as npt

BUCKETS = 2**18
MIN_N, MAX_N = 2, 5
CUSTOMER_WEIGHT = 0.5  # the reply matters, the question only gives context


@lru_cache(maxsize=2**20)
def bucket(feature: str) -> int:
    """Return the bucket of a feature string. Stable across processes and machines."""
    digest = blake2b(feature.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "little") % BUCKETS


def ngrams(text: str) -> set[str]:
    """Return the distinct character n-grams of each word, with word boundaries marked."""
    grams: set[str] = set()
    for word in text.split():
        padded = f" {word} "
        for n in range(MIN_N, MAX_N + 1):
            grams.update(padded[i : i + n] for i in range(len(padded) - n + 1))
    return grams


def featurize(agent: str, customer: str) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float32]]:
    """Return sorted bucket indices and L2-normalized values of an agent turn and its context.

    Input should be the lowercase text without fillers (``NormalizedText.clean``). Values are binary
    per n-gram before normalization; colliding n-grams add up.
    """
    weights: dict[int, float] = {}
    for prefix, text, weight in (("a", agent, 1.0), ("c", customer, CUSTOMER_WEIGHT)):
        for gram in ngrams(text):
            index = bucket(f"{prefix}{gram}")
            weights[index] = weights.get(index, 0.0) + weight
    if not weights:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.float32)
    indices = np.fromiter(sorted(weights), dtype=np.int64, count=len(weights))
    values = np.array([weights[i] for i in indices.tolist()], dtype=np.float32)
    values /= np.float32(np.linalg.norm(values))
    return indices, values
