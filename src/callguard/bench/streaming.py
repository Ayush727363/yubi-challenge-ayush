"""Asyncio simulation of concurrent live calls, measuring decision latency.

Each call plays its turns at the pace of their timestamps, sped up by ``speed``. A turn's decision
latency is the time from its arrival to the end of ``on_turn``: it includes waiting for the event
loop, so it grows when one process carries too many concurrent calls. That is the number a live
guard cares about.
"""

import asyncio
from collections.abc import Callable, Sequence
from time import perf_counter
from typing import Any

from callguard.bench.throughput import summary
from callguard.engine.streaming import StreamingAuditor
from callguard.policy.loader import PolicySet
from callguard.redact import mask
from callguard.schema import CallRecord, Finding, Turn
from callguard.semantic.model import SemanticModel

DEFAULT_GAP_MS = 3000  # pause between turns when a call has no timestamps

Event = dict[str, Any]


async def _play(
    call: CallRecord,
    policy: PolicySet,
    model: SemanticModel | None,
    speed: float,
    latencies: list[float],
    on_event: Callable[[Event], None] | None,
) -> None:
    auditor = StreamingAuditor(call, policy, model=model)
    loop = asyncio.get_running_loop()
    start = loop.time()
    previous_end = 0
    for i, turn in enumerate(call.turns):
        offset_ms = _offset(turn, i, previous_end)
        previous_end = turn.t_end_ms if turn.t_end_ms is not None else offset_ms
        arrival = start + offset_ms / 1000 / speed
        await asyncio.sleep(max(0.0, arrival - loop.time()))
        arrived = perf_counter() - max(0.0, loop.time() - arrival)
        found = auditor.on_turn(turn)
        latency = (perf_counter() - arrived) * 1000
        latencies.append(latency)
        if on_event:
            on_event(_event(call, turn, auditor, found, latency))
    if on_event:
        verdict = auditor.finalize()
        on_event({"call_id": call.call_id, "final": True, "verdict": verdict.verdict.value})


def _offset(turn: Turn, index: int, previous_end: int) -> int:
    if turn.t_start_ms is not None:
        return turn.t_start_ms
    return previous_end + DEFAULT_GAP_MS if index else 0


def _event(
    call: CallRecord, turn: Turn, auditor: StreamingAuditor, found: list[Finding], latency: float
) -> Event:
    """Describe one decision for a live view. Text and evidence are masked (I8)."""
    return {
        "call_id": call.call_id,
        "bot_version": call.bot_version,
        "turn": turn.idx,
        "speaker": turn.speaker.value,
        "text": mask(turn.text),
        "verdict": auditor.level.value,
        "risk_score": auditor.risk_score,
        "findings": [
            {
                "rule_id": f.rule_id,
                "severity": f.severity.value,
                "evidence": f.evidence,
                "turn_idx": f.turn_idx,
                "span": list(f.span) if f.span else None,
                "citation": f.citation,
                "details": {k: v for k, v in f.details.items() if k == "reason"},
            }
            for f in found
        ],
        "latency_ms": round(latency, 3),
    }


async def simulate(
    calls: Sequence[CallRecord],
    policy: PolicySet,
    model: SemanticModel | None = None,
    concurrency: int = 50,
    speed: float = 20.0,
    on_event: Callable[[Event], None] | None = None,
) -> dict[str, Any]:
    """Run up to ``concurrency`` calls at once, starting a new one when another ends."""
    latencies: list[float] = []
    queue = list(calls)
    started = perf_counter()

    async def lane() -> None:
        while queue:
            call = queue.pop(0)
            await _play(call, policy, model, speed, latencies, on_event)

    await asyncio.gather(*(lane() for _ in range(min(concurrency, len(calls)))))
    seconds = perf_counter() - started
    return {
        "calls": len(calls),
        "concurrency": concurrency,
        "speed": speed,
        "turns": len(latencies),
        "seconds": round(seconds, 3),
        "decision_ms": summary(latencies) if latencies else None,
        "turns_per_s": len(latencies) / seconds if seconds else None,
    }
