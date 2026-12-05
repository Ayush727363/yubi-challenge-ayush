"""I13: runtime scores equal the training reference.

`make train` stores raw scores, computed by scikit-learn on its own feature matrices, for texts of
the dev split in ``models/semantic_v1/parity.json``. The runtime numpy scorers must reproduce
them within 1e-6, from text, so features, hashing, tokenizer, encoder and heads are all covered.
"""

from pathlib import Path

import orjson
import pytest

from callguard.semantic.classifier import MODELS_DIR
from callguard.semantic.encoder import EmbeddingScorer, SentenceEncoder
from callguard.semantic.linear import LinearScorer

pytestmark = pytest.mark.invariants

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / MODELS_DIR
PARITY = orjson.loads((MODELS / "parity.json").read_bytes())


def test_parity_fixture_is_not_empty() -> None:
    assert len(PARITY["m1"]) >= 10
    assert any(max(case["m1"]) > 0 for case in PARITY["m1"])  # some cases score a class positively


@pytest.mark.parametrize("case", PARITY["m1"], ids=lambda case: case["agent"][:30])
def test_linear_scorer_matches_training(case: dict[str, object]) -> None:
    scorer = LinearScorer(MODELS / "m1_linear.npz")
    scores = scorer.scores(str(case["agent"]), str(case["customer"]))
    assert scores.tolist() == pytest.approx(case["m1"], abs=1e-6)


def test_embedding_scorer_matches_training() -> None:
    if not PARITY["m2"]:  # M2 was not trained, so it cannot be shipped
        assert "m2" not in orjson.loads((MODELS / "MANIFEST.json").read_bytes())["selected"]
        return
    encoder = SentenceEncoder(MODELS / "minilm_int8.onnx", MODELS / "tokenizer.json")
    scorer = EmbeddingScorer(encoder, MODELS / "m2_head.npz")
    for case in PARITY["m2"]:
        scores = scorer.scores(case["agent"], case["customer"])
        assert scores.tolist() == pytest.approx(case["m2"], abs=1e-6)
