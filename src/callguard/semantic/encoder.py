"""Model M2: MiniLM sentence embeddings (INT8 ONNX) with a logistic-regression head, numpy only.

One ONNX session per process, one thread per session: parallelism comes from processes, and a
single thread keeps latency predictable. Input is cut at ``MAX_TOKENS``, which bounds the time per
turn without a wall-clock timeout (a timeout would make verdicts depend on machine load).
"""

from pathlib import Path

import numpy as np
import numpy.typing as npt
import onnxruntime
from tokenizers import Tokenizer

MAX_TOKENS = 128


class SentenceEncoder:
    """Mean-pooled, L2-normalized sentence embeddings."""

    def __init__(self, model: Path, tokenizer: Path) -> None:
        """Load the quantized model and its tokenizer."""
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(
            str(model), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(tokenizer))
        self._tokenizer.enable_truncation(MAX_TOKENS)

    def embed(self, text: str) -> npt.NDArray[np.float32]:
        """Return the embedding of one text."""
        encoding = self._tokenizer.encode(text)
        ids = np.array([encoding.ids], dtype=np.int64)
        mask = np.array([encoding.attention_mask], dtype=np.int64)
        feeds = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feeds["token_type_ids"] = np.zeros_like(ids)
        hidden: npt.NDArray[np.float32] = np.asarray(self._session.run(None, feeds)[0][0])
        weights = mask[0].astype(np.float32)[:, None]
        pooled: npt.NDArray[np.float32] = (hidden * weights).sum(axis=0) / max(
            float(weights.sum()), 1.0
        )
        norm = float(np.linalg.norm(pooled))
        result: npt.NDArray[np.float32] = (pooled / norm if norm else pooled).astype(np.float32)
        return result


class EmbeddingScorer:
    """One-vs-rest logistic head on [agent embedding, customer embedding]."""

    def __init__(self, encoder: SentenceEncoder, head: Path) -> None:
        """Load the head's weights ``(classes, 2 x dimensions)`` and biases."""
        self._encoder = encoder
        with np.load(head, allow_pickle=False) as data:
            self.classes: tuple[str, ...] = tuple(str(c) for c in data["classes"])
            self.weights: npt.NDArray[np.float64] = data["weights"].astype(np.float64)
            self.bias: npt.NDArray[np.float64] = data["bias"].astype(np.float64)

    def features(self, agent: str, customer: str) -> npt.NDArray[np.float64]:
        """Return the head's input for an agent turn and the customer turn before it."""
        empty = np.zeros(self.weights.shape[1] // 2, dtype=np.float32)
        context = self._encoder.embed(customer) if customer else empty
        return np.concatenate([self._encoder.embed(agent), context]).astype(np.float64)

    def scores(self, agent: str, customer: str) -> npt.NDArray[np.float64]:
        """Return the raw score of every class."""
        return self.weights @ self.features(agent, customer) + self.bias
