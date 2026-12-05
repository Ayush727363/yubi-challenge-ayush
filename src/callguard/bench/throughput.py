"""Latency per turn and per call, measured on one core with the same code path as an audit."""

from collections.abc import Sequence
from time import perf_counter
from typing import Any

from callguard.engine.streaming import StreamingAuditor
from callguard.eval.stats import bootstrap_ci, percentile
from callguard.policy.loader import PolicySet
from callguard.schema import CallRecord
from callguard.semantic.model import SemanticModel

# SPEC 1: 100,000 calls a day, about 18 turns each, in an 11 hour window.
LOAD_TURNS_PER_S = {"average": 45.0, "peak_3x": 135.0, "stress_10x": 1350.0}


def measure_latency(
    calls: Sequence[CallRecord], policy: PolicySet, model: SemanticModel | None = None
) -> dict[str, Any]:
    """Replay calls turn by turn and time each decision.

    A turn's latency is the time ``on_turn`` takes, which includes the end of the speech it closes.
    A call's latency adds ``finalize``.
    """
    per_turn: list[float] = []
    per_call: list[float] = []
    for call in calls:
        auditor = StreamingAuditor(call, policy, model=model)
        call_ms = 0.0
        for turn in call.turns:
            started = perf_counter()
            auditor.on_turn(turn)
            elapsed = (perf_counter() - started) * 1000
            per_turn.append(elapsed)
            call_ms += elapsed
        started = perf_counter()
        auditor.finalize()
        per_call.append(call_ms + (perf_counter() - started) * 1000)
    if not per_turn:
        return {"turns": 0}
    seconds = sum(per_call) / 1000
    turns_per_s = len(per_turn) / seconds if seconds else None
    return {
        "calls": len(per_call),
        "turns": len(per_turn),
        "per_turn_ms": summary(per_turn),
        "per_call_ms": summary(per_call),
        "turns_per_s_one_core": turns_per_s,
    }


def summary(values: Sequence[float]) -> dict[str, Any]:
    """Return p50, p95 and p99 with seeded bootstrap 95 % intervals."""
    return {
        name: {"value": percentile(values, q), "ci95": list(bootstrap_ci(values, q))}
        for name, q in (("p50", 50.0), ("p95", 95.0), ("p99", 99.0))
    }


def headroom(turns_per_s: float | None) -> dict[str, float | None]:
    """Return measured capacity divided by each load level of SPEC 1."""
    return {
        level: (turns_per_s / load if turns_per_s else None)
        for level, load in LOAD_TURNS_PER_S.items()
    }
