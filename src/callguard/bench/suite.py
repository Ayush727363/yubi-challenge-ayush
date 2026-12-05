"""`make bench`: the longer benchmark, compared with the load of SPEC 1.

Throughput is measured at 1 and N workers on the generated test split; latency per turn on one core;
the live simulation at rising concurrency, where waiting for the event loop becomes visible.
"""

import asyncio
from pathlib import Path
from time import perf_counter
from typing import Any

from callguard.bench.streaming import simulate
from callguard.bench.throughput import LOAD_TURNS_PER_S, headroom, measure_latency
from callguard.engine.batch import audit_many, default_workers
from callguard.generator.archetypes import load_seeds
from callguard.generator.build import make_split
from callguard.io import load
from callguard.policy.loader import load_policies
from callguard.schema import CallRecord
from callguard.semantic.classifier import MODELS_DIR, load_model

CONCURRENCY = (10, 50, 100)
SPEED = 50.0


def _test_calls(data: Path, limit: int) -> list[CallRecord]:
    path = data / "generated" / "test.jsonl"
    if not path.exists():
        files, _ = make_split(load_seeds(data / "seeds"), "test")
        path.parent.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (path.parent / name).write_bytes(content)
    return [r for r in load(path) if isinstance(r, CallRecord)][:limit]


def benchmark(
    calls: int = 2000, data: Path = Path("data"), policies: Path = Path("policies")
) -> dict[str, Any]:
    """Return throughput, latency and live-simulation results with the shipped model."""
    records = _test_calls(data, calls)
    policy = load_policies(policies)
    model = load_model(policy.lexicon, MODELS_DIR)
    models = None if model.degraded else MODELS_DIR
    turns = sum(len(call.turns) for call in records)
    throughput = {}
    for workers in sorted({1, default_workers()}):
        started = perf_counter()
        audit_many(records, policies, workers, models)
        seconds = perf_counter() - started
        throughput[str(workers)] = {
            "seconds": round(seconds, 2),
            "turns_per_s": turns / seconds,
            "calls_per_s": len(records) / seconds,
            "headroom": headroom(turns / seconds),
        }
    streaming = {
        str(n): asyncio.run(simulate(records[: 2 * n], policy, model, n, SPEED))
        for n in CONCURRENCY
    }
    return {
        "calls": len(records),
        "turns": turns,
        "model_sha": model.sha,
        "load_turns_per_s": LOAD_TURNS_PER_S,
        "throughput": throughput,
        "latency_one_core": measure_latency(records[:500], policy, model),
        "streaming": streaming,
    }


def bench_lines(report: dict[str, Any]) -> list[str]:
    """Return a short human-readable summary."""
    lines = [f"{report['calls']} calls, {report['turns']} turns, model {report['model_sha']}"]
    for workers, row in report["throughput"].items():
        lines.append(
            f"{workers} workers: {row['turns_per_s']:.0f} turns/s, "
            f"{row['calls_per_s']:.1f} calls/s, {row['headroom']['stress_10x']:.2f}x the 10x load"
        )
    p99 = report["latency_one_core"]["per_turn_ms"]["p99"]
    lines.append(f"per turn, one core: p99 {p99['value']:.2f} ms {p99['ci95']}")
    for n, row in report["streaming"].items():
        decision = row["decision_ms"]["p99"]
        lines.append(f"live, {n} concurrent calls: decision p99 {decision['value']:.2f} ms")
    return lines
