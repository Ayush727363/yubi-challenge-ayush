"""Features, calibration and loading of the trained semantic models."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from callguard.normalize import normalize
from callguard.policy.loader import load_policies
from callguard.policy.params import SemanticClass
from callguard.semantic.calibrate import Calibrator
from callguard.semantic.classifier import MODELS_DIR, load_model
from callguard.semantic.features import BUCKETS, bucket, featurize, ngrams

ROOT = Path(__file__).resolve().parents[2]
LEXICON = load_policies(ROOT / "policies").lexicon


def test_ngrams_mark_word_boundaries() -> None:
    assert ngrams("ab") == {" a", "ab", "b ", " ab", "ab ", " ab "}


def test_buckets_are_the_same_in_another_process() -> None:
    """Python's own hash() would differ here; blake2b does not."""
    code = "from callguard.semantic.features import bucket; print(bucket('ajail'))"
    environment = {**os.environ, "PYTHONHASHSEED": "123"}
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=environment
    )
    assert int(result.stdout) == bucket("ajail") == 25859


def test_features_are_normalized_and_separate_speakers() -> None:
    indices, values = featurize("police aayegi", "")
    assert np.all(np.diff(indices) > 0) and indices.max() < BUCKETS
    assert float(np.linalg.norm(values)) == pytest.approx(1.0)
    said_by_customer, _ = featurize("", "police aayegi")
    assert set(indices.tolist()).isdisjoint(said_by_customer.tolist())
    assert featurize("", "")[0].size == 0


def test_calibrator_interpolates_and_refuses_bad_tables() -> None:
    calibrator = Calibrator((0.0, 1.0), (0.1, 0.9))
    assert (calibrator(-5), calibrator(0.5), calibrator(7)) == (0.1, pytest.approx(0.5), 0.9)
    for x, y in [((1.0, 0.0), (0.1, 0.2)), ((0.0, 1.0), (0.9, 0.1)), ((0.0,), (1.5,)), ((), ())]:
        with pytest.raises(ValueError):
            Calibrator(x, y)


def test_shipped_model_loads_and_classifies() -> None:
    model = load_model(LEXICON, ROOT / MODELS_DIR)
    assert model.degraded is None
    assert model.sha != "lexicon"
    threat = normalize("Hamare ladke aaj raat aapke ghar pahunch jayenge, sambhal ke rehna.")
    found = model.classify(threat, normalize("abhi paise nahi hain"))
    assert SemanticClass.THREAT in found
    polite = model.classify(normalize("Thank you for your time, have a good day."), None)
    assert all(e.probability < 0.5 for e in polite.values())


def test_missing_or_altered_models_fall_back_to_the_vocabulary(tmp_path: Path) -> None:
    missing = load_model(LEXICON, tmp_path / "nothing")
    assert (missing.sha, missing.members) == ("lexicon", ())
    assert missing.degraded

    copy = tmp_path / "models"
    shutil.copytree(ROOT / MODELS_DIR, copy)
    target = copy / "m1_calibration.json"
    target.write_bytes(target.read_bytes().replace(b"0", b"1", 1))
    altered = load_model(LEXICON, copy)
    assert altered.sha == "lexicon"
    assert "does not match" in str(altered.degraded)
