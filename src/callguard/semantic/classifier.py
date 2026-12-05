"""The shipped semantic model: the vocabulary (M0) plus trained classifiers, loaded from a manifest.

Classifier evidence covers the whole turn and is never deterministic: it can raise a finding to
REVIEW or, above the block threshold, BLOCK, but the vocabulary's strong phrases stay certain.
If the model files are missing or altered, the vocabulary alone is used and ``degraded`` says why.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np
import numpy.typing as npt
import orjson

from callguard.normalize import NormalizedText
from callguard.policy.models import Lexicon
from callguard.policy.params import SemanticClass
from callguard.semantic.calibrate import Calibrator
from callguard.semantic.encoder import EmbeddingScorer, SentenceEncoder
from callguard.semantic.lexicon import LexiconModel
from callguard.semantic.linear import LinearScorer
from callguard.semantic.model import Evidence

MODELS_DIR = Path("models/semantic_v1")
REPORT_FLOOR = 0.05  # below this a class is left out, as the protocol asks for missing evidence

Scores = Callable[[str, str], npt.NDArray[np.float64]]


@dataclass(frozen=True, slots=True)
class Member:
    """A trained scorer and the calibrator of each of its classes."""

    name: str
    classes: tuple[str, ...]
    scores: Scores
    calibrators: Mapping[str, Calibrator]


@dataclass(frozen=True)
class ClassifierModel:
    """Vocabulary evidence, plus the mean calibrated probability of the trained members."""

    lexicon: LexiconModel
    members: Sequence[Member]
    sha: str
    degraded: str | None = None
    _cache: dict[tuple[str, str], dict[str, float]] = field(default_factory=dict, compare=False)

    def probabilities(self, agent: str, customer: str) -> dict[str, float]:
        """Return the calibrated probability of each class for cleaned texts."""
        key = (agent, customer)
        if key not in self._cache:
            if len(self._cache) > 4096:
                self._cache.clear()
            totals: dict[str, list[float]] = {}
            for member in self.members:
                raw = member.scores(agent, customer)
                for label, score in zip(member.classes, raw.tolist(), strict=True):
                    totals.setdefault(label, []).append(member.calibrators[label](score))
            self._cache[key] = {label: sum(v) / len(v) for label, v in totals.items()}
        return self._cache[key]

    def classify(
        self, agent: NormalizedText, customer: NormalizedText | None
    ) -> Mapping[SemanticClass, Evidence]:
        """Return vocabulary evidence, raised by classifier probabilities where these are higher."""
        found = dict(self.lexicon.classify(agent, customer))
        if not self.members:
            return found
        context = customer.clean.text if customer else ""
        for label, probability in self.probabilities(agent.clean.text, context).items():
            semantic_class = SemanticClass(label)
            known = found.get(semantic_class)
            if probability < REPORT_FLOOR or (
                known and (known.deterministic or known.probability >= probability)
            ):
                continue
            found[semantic_class] = Evidence(probability, False, 0, len(agent.original))
        return found


def load_model(lexicon: Lexicon, directory: Path = MODELS_DIR) -> ClassifierModel:
    """Load the model chosen in ``MANIFEST.json``, checking every file against its sha256."""
    vocabulary = LexiconModel(lexicon)
    try:
        manifest = orjson.loads((directory / "MANIFEST.json").read_bytes())
        for name, entry in manifest["files"].items():
            if sha256((directory / name).read_bytes()).hexdigest() != entry["sha256"]:
                raise ValueError(f"{name} does not match MANIFEST.json")
        members = [_member(name, manifest, directory) for name in manifest["selected"]]
    except (OSError, ValueError, KeyError) as error:
        return ClassifierModel(vocabulary, (), "lexicon", f"{type(error).__name__}: {error}")
    return ClassifierModel(vocabulary, tuple(members), manifest["model_sha"][:16])


@lru_cache(maxsize=4)
def _encoder(model: Path, tokenizer: Path) -> SentenceEncoder:
    return SentenceEncoder(model, tokenizer)


def _member(name: str, manifest: dict[str, object], directory: Path) -> Member:
    calibration = orjson.loads((directory / f"{name}_calibration.json").read_bytes())
    calibrators = {label: Calibrator.from_json(data) for label, data in calibration.items()}
    if name == "m1":
        linear = LinearScorer(directory / "m1_linear.npz")
        return Member(name, linear.classes, linear.scores, calibrators)
    if name == "m2":
        encoder = _encoder(directory / "minilm_int8.onnx", directory / "tokenizer.json")
        head = EmbeddingScorer(encoder, directory / "m2_head.npz")
        return Member(name, head.classes, head.scores, calibrators)
    raise ValueError(f"unknown model {name}")
