"""Benchmarks and the live simulation measure what they claim, and leak nothing."""

import asyncio
from pathlib import Path
from typing import Any

from callguard.bench.streaming import simulate
from callguard.bench.throughput import LOAD_TURNS_PER_S, headroom, measure_latency
from callguard.engine.auditor import audit_call
from callguard.io import load
from callguard.policy.loader import load_policies
from callguard.schema import CallRecord

ROOT = Path(__file__).resolve().parents[2]
POLICY = load_policies(ROOT / "policies")
CALLS = [r for r in load(ROOT / "data" / "sample" / "calls.jsonl") if isinstance(r, CallRecord)][
    :12
]


def test_simulation_decides_every_turn_and_ends_with_the_audit_verdict() -> None:
    events: list[dict[str, Any]] = []
    result = asyncio.run(
        simulate(CALLS, POLICY, None, concurrency=5, speed=1e6, on_event=events.append)
    )

    turns = sum(len(call.turns) for call in CALLS)
    assert result["turns"] == turns
    assert result["decision_ms"]["p99"]["value"] >= result["decision_ms"]["p50"]["value"] >= 0
    finals = {e["call_id"]: e["verdict"] for e in events if e.get("final")}
    assert finals == {call.call_id: audit_call(call, POLICY).verdict.value for call in CALLS}
    assert len([e for e in events if not e.get("final")]) == turns


def test_live_events_are_masked() -> None:
    call = CallRecord.model_validate(
        {
            "call_id": "pii",
            "turns": [{"speaker": "agent", "text": "Aadhaar 9999 1234 5678 9012 hai"}],
        }
    )
    events: list[dict[str, Any]] = []
    asyncio.run(simulate([call], POLICY, None, speed=1e6, on_event=events.append))
    assert "1234" not in str(events)


def test_latency_and_headroom() -> None:
    result = measure_latency(CALLS, POLICY)
    assert result["turns"] == sum(len(call.turns) for call in CALLS)
    assert result["per_turn_ms"]["p50"]["value"] <= result["per_turn_ms"]["p99"]["value"]
    assert headroom(270.0)["average"] == 270.0 / LOAD_TURNS_PER_S["average"]
    assert headroom(None)["peak_3x"] is None
