"""Train, calibrate, select and export the semantic models (offline; `make train`).

M1: hashed character n-grams + logistic regression.
M2: MiniLM INT8 embeddings + logistic regression.
Calibration (isotonic), model selection and thresholds use dev only; test is used once, for the
ablation table. Everything is seeded. Needs the `training` dependency group and, for M2, the network
(to download the pinned MiniLM revision once).
"""

# ruff: noqa: D103, ANN401, S101, S311 - an offline script: small helpers, seeded random on purpose

import argparse
import multiprocessing
import random
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np
import orjson
import scipy.sparse as sp
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from callguard.generator.archetypes import load_seeds
from callguard.generator.build import make_split
from callguard.normalize import normalize
from callguard.policy.loader import load_policies
from callguard.policy.params import SemanticClass
from callguard.semantic.encoder import SentenceEncoder
from callguard.semantic.features import BUCKETS, featurize
from callguard.semantic.lexicon import LexiconModel

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models" / "semantic_v1"
CLASSES = tuple(c.value for c in SemanticClass)
RULE_CLASSES = tuple(c for c in CLASSES if c != "PRESSURE")  # PRESSURE is wrong only after signals
MINILM = {
    "repo": "sentence-transformers/all-MiniLM-L6-v2",
    "revision": "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    "licence": "Apache-2.0",
}
SEED = 0
REVIEW_BUDGET = 0.02  # share of clean calls a classifier alone may send to review
BLOCK_PRECISION = 0.95
WEAK = 0.6  # probability of a weak vocabulary phrase (semantic/lexicon.py)
# Of SPEC's 25 ms p99 per turn, the rest of the engine needs about 1-3 ms on this laptop.
LATENCY_BUDGET_MS = 15.0
M2_NEGATIVES = 6000


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


# --- Data ----------------------------------------------------------------------------------------


def rows(split: str) -> tuple[list[dict[str, Any]], set[str]]:
    """Return the agent-turn rows of a split, with cleaned text, and the ids of its clean calls."""
    data = ROOT / "data" / "generated"
    if not (data / f"{split}_turns.jsonl").exists():
        files, _ = make_split(load_seeds(ROOT / "data" / "seeds"), split)
        data.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (data / name).write_bytes(content)
    result = []
    for line in (data / f"{split}_turns.jsonl").read_bytes().splitlines():
        row = orjson.loads(line)
        agent, customer = normalize(row["agent_text"]), normalize(row["previous_customer_text"])
        row["agent"], row["customer"] = agent.clean.text, customer.clean.text
        row["normalized"] = (agent, customer)
        result.append(row)
    clean = {
        call["call_id"]
        for call in map(orjson.loads, (data / f"{split}.jsonl").read_bytes().splitlines())
        if not call["labels"]
    }
    return result, clean


def targets(data: Sequence[dict[str, Any]]) -> np.ndarray:
    return np.array([[c in row["classes"] for c in CLASSES] for row in data], dtype=bool)


# --- Models --------------------------------------------------------------------------------------


def hashed(data: Sequence[dict[str, Any]]) -> sp.csr_matrix:
    indptr, indices, values = [0], [], []
    for row in data:
        i, v = featurize(row["agent"], row["customer"])
        indices.append(i)
        values.append(v.astype(np.float64))
        indptr.append(indptr[-1] + len(i))
    return sp.csr_matrix(
        (np.concatenate(values), np.concatenate(indices), np.array(indptr)),
        shape=(len(data), BUCKETS),
    )


def fit_heads(x: Any, y: np.ndarray, c: float) -> tuple[np.ndarray, np.ndarray]:
    weights, biases = [], []
    for k in range(len(CLASSES)):
        model = LogisticRegression(
            C=c, class_weight="balanced", solver="liblinear", random_state=SEED, max_iter=2000
        )
        model.fit(x, y[:, k])
        weights.append(model.coef_[0])
        biases.append(model.intercept_[0])
    return np.array(weights, dtype=np.float64), np.array(biases, dtype=np.float64)


def raw_scores(x: Any, weights: np.ndarray, bias: np.ndarray) -> np.ndarray:
    return np.asarray(x @ weights.T) + bias


_worker_encoder: SentenceEncoder | None = None


def _start(model: str, tokenizer: str) -> None:
    global _worker_encoder
    _worker_encoder = SentenceEncoder(Path(model), Path(tokenizer))


def _embed(texts: list[str]) -> list[np.ndarray]:
    assert _worker_encoder is not None
    return [_worker_encoder.embed(t) for t in texts]


def embeddings(texts: set[str], model: Path, tokenizer: Path) -> dict[str, np.ndarray]:
    """Embed distinct texts on all cores, with the runtime encoder (one thread per process)."""
    unique = sorted(texts - {""})
    chunks = [unique[i : i + 200] for i in range(0, len(unique), 200)]
    with multiprocessing.get_context("spawn").Pool(
        8, initializer=_start, initargs=(str(model), str(tokenizer))
    ) as pool:
        vectors = [v for chunk in pool.map(_embed, chunks) for v in chunk]
    return dict(zip(unique, vectors, strict=True))


def cached_embeddings(texts: set[str], model: Path, tokenizer: Path) -> dict[str, np.ndarray]:
    """Embed texts, reusing a cache that belongs to exactly this model file."""
    key = sha256(model.read_bytes()).hexdigest()[:16]
    cache = ROOT / "training" / ".cache" / f"embeddings-{key}.npz"
    table: dict[str, np.ndarray] = {}
    if cache.exists():
        with np.load(cache, allow_pickle=False) as data:
            table = dict(zip(data["texts"].tolist(), data["vectors"], strict=True))
    missing = texts - set(table) - {""}
    if missing:
        table.update(embeddings(missing, model, tokenizer))
        cache.parent.mkdir(parents=True, exist_ok=True)
        names = sorted(table)
        np.savez(cache, texts=np.array(names), vectors=np.array([table[t] for t in names]))
    return table


def embedded(data: Sequence[dict[str, Any]], table: dict[str, np.ndarray], dims: int) -> np.ndarray:
    empty = np.zeros(dims, dtype=np.float32)
    return np.array(
        [
            np.concatenate([table.get(r["agent"], empty), table.get(r["customer"], empty)])
            for r in data
        ],
        dtype=np.float64,
    )


def calibrate(scores: np.ndarray, y: np.ndarray) -> dict[str, dict[str, list[float]]]:
    result = {}
    for k, label in enumerate(CLASSES):
        iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(
            scores[:, k], y[:, k]
        )
        result[label] = {"x": iso.X_thresholds_.tolist(), "y": iso.y_thresholds_.tolist()}
    return result


def apply(calibration: dict[str, dict[str, list[float]]], scores: np.ndarray) -> np.ndarray:
    return np.column_stack(
        [
            np.interp(scores[:, k], calibration[c]["x"], calibration[c]["y"])
            for k, c in enumerate(CLASSES)
        ]
    )


def lexicon_probabilities(data: Sequence[dict[str, Any]], model: LexiconModel) -> np.ndarray:
    out = np.zeros((len(data), len(CLASSES)))
    for i, row in enumerate(data):
        for label, evidence in model.classify(*row["normalized"]).items():
            out[i, CLASSES.index(label.value)] = evidence.probability
    return out


# --- Selection, thresholds and metrics -----------------------------------------------------------


def per_class(p: np.ndarray, y: np.ndarray, threshold: float) -> dict[str, dict[str, float | None]]:
    result = {}
    for k, label in enumerate(CLASSES):
        predicted = p[:, k] >= threshold
        tp = int((predicted & y[:, k]).sum())
        fp, fn = int((predicted & ~y[:, k]).sum()), int((~predicted & y[:, k]).sum())
        precision = tp / (tp + fp) if tp + fp else None
        recall = tp / (tp + fn) if tp + fn else None
        f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0
        result[label] = {
            "support": int(y[:, k].sum()),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        }
    return result


def macro_f1(p: np.ndarray, y: np.ndarray, threshold: float) -> float:
    return float(np.mean([m["f1"] for m in per_class(p, y, threshold).values()]))


def ece(p: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    flat_p, flat_y = p.ravel(), y.ravel().astype(float)
    index = np.minimum((flat_p * bins).astype(int), bins - 1)
    total = 0.0
    for b in range(bins):
        members = index == b
        if members.any():
            total += members.mean() * abs(flat_p[members].mean() - flat_y[members].mean())
    return float(total)


def reliability(
    p: np.ndarray, y: np.ndarray, bins: int = 10
) -> list[dict[str, float | int | None]]:
    flat_p, flat_y = p.ravel(), y.ravel().astype(float)
    index = np.minimum((flat_p * bins).astype(int), bins - 1)
    return [
        {
            "low": b / bins,
            "high": (b + 1) / bins,
            "count": int((index == b).sum()),
            "mean_probability": float(flat_p[index == b].mean()) if (index == b).any() else None,
            "observed_rate": float(flat_y[index == b].mean()) if (index == b).any() else None,
        }
        for b in range(bins)
    ]


def thresholds(
    p: np.ndarray, y: np.ndarray, data: Sequence[dict[str, Any]], clean: set[str]
) -> dict[str, float]:
    """Review: smallest threshold that sends at most 2 % of clean dev calls to review.
    Block: smallest threshold at or above it with pooled precision >= 0.95 on dev turns.

    The thresholds also judge the vocabulary's weak phrases (probability WEAK). Review is therefore
    capped at WEAK and block kept above it, so a weak phrase still means review, never a block."""
    columns = [CLASSES.index(c) for c in RULE_CLASSES]
    per_call: dict[str, float] = {}
    for row, probs in zip(data, p[:, columns], strict=True):
        if row["call_id"] in clean:
            per_call[row["call_id"]] = max(per_call.get(row["call_id"], 0.0), float(probs.max()))
    grid = [round(0.05 + 0.01 * i, 2) for i in range(95)]
    review = next(
        (t for t in grid if np.mean([v >= t for v in per_call.values()]) <= REVIEW_BUDGET), WEAK
    )
    review = min(review, WEAK)
    block = 0.99
    for t in (g for g in grid if g >= max(review, WEAK + 0.01)):
        predicted = p[:, columns] >= t
        tp = (predicted & y[:, columns]).sum()
        if predicted.sum() and tp / predicted.sum() >= BLOCK_PRECISION:
            block = t
            break
    return {"review_threshold": review, "block_threshold": block}


def latency_ms(score: Any, data: Sequence[dict[str, Any]]) -> dict[str, float]:
    times = []
    for row in data:
        started = time.perf_counter()
        score(row)
        times.append((time.perf_counter() - started) * 1000)
    return {"p50": float(np.percentile(times, 50)), "p99": float(np.percentile(times, 99))}


def file_entry(path: Path) -> dict[str, Any]:
    return {"sha256": sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size}


# --- Main ----------------------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-m2", action="store_true", help="train M1 only")
    parser.add_argument("--c", type=float, default=4.0, help="inverse regularization of M1")
    args = parser.parse_args()
    random.seed(SEED)
    np.random.seed(SEED)
    started = time.perf_counter()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    OUT.mkdir(parents=True, exist_ok=True)
    policy = load_policies(ROOT / "policies")
    lexicon = LexiconModel(policy.lexicon)

    log("loading rows")
    train, _ = rows("train")
    dev, dev_clean = rows("dev")
    test, _ = rows("test")
    y_train, y_dev, y_test = targets(train), targets(dev), targets(test)
    log(f"rows train {len(train)} dev {len(dev)} test {len(test)}")

    log("M1: features and training")
    x_train, x_dev, x_test = hashed(train), hashed(dev), hashed(test)
    w1, b1 = fit_heads(x_train, y_train, args.c)
    np.savez_compressed(OUT / "m1_linear.npz", classes=np.array(CLASSES), weights=w1, bias=b1)
    cal1 = calibrate(raw_scores(x_dev, w1, b1), y_dev)
    (OUT / "m1_calibration.json").write_bytes(orjson.dumps(cal1))
    probs = {
        "m1": {
            "dev": apply(cal1, raw_scores(x_dev, w1, b1)),
            "test": apply(cal1, raw_scores(x_test, w1, b1)),
        }
    }

    m2_parity: list[dict[str, Any]] = []
    if not args.skip_m2:
        from huggingface_hub import hf_hub_download
        from onnxruntime.quantization import QuantType, quantize_dynamic

        log("M2: download and quantize")
        fp32 = Path(hf_hub_download(MINILM["repo"], "onnx/model.onnx", revision=MINILM["revision"]))
        tokenizer = Path(
            hf_hub_download(MINILM["repo"], "tokenizer.json", revision=MINILM["revision"])
        )
        (OUT / "tokenizer.json").write_bytes(tokenizer.read_bytes())
        quantize_dynamic(fp32, OUT / "minilm_int8.onnx", weight_type=QuantType.QInt8)
        rng = random.Random(SEED)
        positives = [r for r, t in zip(train, y_train, strict=True) if t.any()]
        negatives = [r for r, t in zip(train, y_train, strict=True) if not t.any()]
        subset = positives + rng.sample(negatives, min(M2_NEGATIVES, len(negatives)))
        texts = {
            t for data in (subset, dev, test) for r in data for t in (r["agent"], r["customer"])
        }
        log(f"M2: embedding {len(texts)} texts")
        table = cached_embeddings(texts, OUT / "minilm_int8.onnx", OUT / "tokenizer.json")
        dims = len(next(iter(table.values())))
        e_train, e_dev, e_test = (embedded(d, table, dims) for d in (subset, dev, test))
        w2, b2 = fit_heads(e_train, targets(subset), 1.0)
        np.savez_compressed(OUT / "m2_head.npz", classes=np.array(CLASSES), weights=w2, bias=b2)
        cal2 = calibrate(raw_scores(e_dev, w2, b2), y_dev)
        (OUT / "m2_calibration.json").write_bytes(orjson.dumps(cal2))
        probs["m2"] = {
            "dev": apply(cal2, raw_scores(e_dev, w2, b2)),
            "test": apply(cal2, raw_scores(e_test, w2, b2)),
        }
        probs["m1+m2"] = {s: (probs["m1"][s] + probs["m2"][s]) / 2 for s in ("dev", "test")}
        m2_parity = [
            {
                "agent": r["agent"],
                "customer": r["customer"],
                "m2": raw_scores(e_dev[i : i + 1], w2, b2)[0].tolist(),
            }
            for i, r in enumerate(dev)
            if i % 271 == 0
        ][:20]

    scorers = {"m0": lambda r: lexicon.classify(*r["normalized"])}
    from callguard.semantic.linear import LinearScorer

    linear = LinearScorer(OUT / "m1_linear.npz")
    scorers["m1"] = lambda r: linear.scores(r["agent"], r["customer"])
    if "m2" in probs:
        from callguard.semantic.encoder import EmbeddingScorer

        encoder = SentenceEncoder(OUT / "minilm_int8.onnx", OUT / "tokenizer.json")
        head = EmbeddingScorer(encoder, OUT / "m2_head.npz")
        scorers["m2"] = lambda r: head.scores(r["agent"], r["customer"])
        scorers["m1+m2"] = lambda r: (scorers["m1"](r), scorers["m2"](r))
    log("selection and thresholds on dev")
    m0 = {"dev": lexicon_probabilities(dev, lexicon), "test": lexicon_probabilities(test, lexicon)}
    candidates = {"m0": m0}
    for name, p in probs.items():
        candidates[f"m0+{name}"] = {s: np.maximum(m0[s], p[s]) for s in ("dev", "test")}
    dev_scores = {name: macro_f1(p["dev"], y_dev, 0.5) for name, p in candidates.items()}
    timing = dev[:300]
    costs = {"m0": latency_ms(scorers["m0"], timing)["p99"]}
    for name in candidates:
        if name != "m0":
            base = name.split("+", 1)[1]
            costs[name] = costs["m0"] + latency_ms(scorers[base], timing)["p99"]
    affordable = [name for name in candidates if costs[name] <= LATENCY_BUDGET_MS] or ["m0"]
    chosen = max(affordable, key=lambda name: (round(dev_scores[name], 4), -len(name)))
    log(f"dev p99 ms per turn {costs}; within {LATENCY_BUDGET_MS} ms: {affordable}")
    selected = [] if chosen == "m0" else chosen.split("+", 1)[1].split("+")
    chosen_classifier = (
        probs["+".join(selected)]["dev"] if selected else np.zeros_like(y_dev, dtype=float)
    )
    limits = (
        thresholds(chosen_classifier, y_dev, dev, dev_clean)
        if selected
        else {"review_threshold": 0.5, "block_threshold": 0.9}
    )
    log(f"dev macro-F1 {dev_scores}; selected {chosen}; thresholds {limits}")

    log("ablation on test")
    timing_rows = test[:300]
    ablation: dict[str, Any] = {
        "run_id": run_id,
        "threshold": limits["review_threshold"],
        "models": {},
    }
    for name, p in {
        **{"m0": m0},
        **probs,
        **{k: v for k, v in candidates.items() if k != "m0"},
    }.items():
        threshold = 0.5 if name == "m0" else limits["review_threshold"]
        base = name.split("+", 1)[1] if name.startswith("m0+") else name
        ablation["models"][name] = {
            "dev_macro_f1": dev_scores.get(name, macro_f1(p["dev"], y_dev, 0.5)),
            "test_macro_f1": macro_f1(p["test"], y_test, threshold),
            "test_per_class": per_class(p["test"], y_test, threshold),
            "test_ece": ece(p["test"], y_test),
            "latency_ms": latency_ms(scorers[base], timing_rows) if base in scorers else None,
        }
    ablation["selected"] = chosen
    ablation["reliability_selected_test"] = reliability(candidates[chosen]["test"], y_test)
    (OUT / "ablation.json").write_bytes(orjson.dumps(ablation, option=orjson.OPT_INDENT_2))

    parity = {
        "m1": [
            {
                "agent": r["agent"],
                "customer": r["customer"],
                "m1": raw_scores(x_dev[i], w1, b1)[0].tolist(),
            }
            for i, r in enumerate(dev)
            if i % 271 == 0
        ][:20],
        "m2": m2_parity,
    }
    (OUT / "parity.json").write_bytes(orjson.dumps(parity, option=orjson.OPT_INDENT_2))

    names = ["m1_linear.npz", "m1_calibration.json"]
    if "m2" in probs:
        names += ["m2_head.npz", "m2_calibration.json", "minilm_int8.onnx", "tokenizer.json"]
    files = {name: file_entry(OUT / name) for name in names}
    model_files = [n for n in names if any(n.startswith(m) for m in selected)] + (
        ["minilm_int8.onnx", "tokenizer.json"] if "m2" in selected else []
    )
    model_sha = (
        sha256("".join(files[n]["sha256"] for n in sorted(model_files)).encode()).hexdigest()
        if selected
        else "lexicon"
    )
    manifest = {
        "run_id": run_id,
        "selected": selected,
        "model_sha": model_sha,
        "files": files,
        "thresholds": limits,
        "dev_macro_f1": dev_scores,
        "classes": CLASSES,
        "features": {"hash": "blake2b-64", "buckets": BUCKETS, "char_ngrams": [2, 5]},
        "minilm": {
            **MINILM,
            "url": f"https://huggingface.co/{MINILM['repo']}",
            "quantization": "dynamic INT8 (onnxruntime)",
        },
        "training": {
            "seed": SEED,
            "train_rows": len(train),
            "dev_rows": len(dev),
            "test_rows": len(test),
            "seconds": round(time.perf_counter() - started, 1),
            "python": sys.version.split()[0],
        },
    }
    (OUT / "MANIFEST.json").write_bytes(
        orjson.dumps(manifest, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE)
    )
    log(f"done in {manifest['training']['seconds']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
