"""Audits many calls on several processes, sharded by call_id.

Each call is audited whole by one process, so no state is shared between processes. The output is in
input order whatever the number of workers, and equal to a sequential audit (invariants I1, I11).
"""

import multiprocessing
import os
from collections.abc import Sequence
from hashlib import blake2b
from pathlib import Path

from callguard.engine.auditor import audit_call
from callguard.policy.loader import PolicySet, load_policies
from callguard.schema import CallRecord, Verdict
from callguard.semantic.model import SemanticModel

# Below this many calls, starting processes costs more than it saves.
MIN_CALLS_PER_WORKER = 25

_policy: PolicySet | None = None
_model: SemanticModel | None = None


def default_workers() -> int:
    """Return the number of worker processes: the CPUs this process may use, at most 8."""
    affinity = getattr(os, "sched_getaffinity", None)  # Linux only
    available = len(affinity(0)) if affinity else os.cpu_count() or 1
    return max(1, min(available, 8))


def shard_of(call_id: str, shards: int) -> int:
    """Return the shard of a call. A stable hash, unlike ``hash()``, which changes per process."""
    digest = blake2b(call_id.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % shards


def audit_many(
    calls: Sequence[CallRecord],
    policies: Path,
    workers: int = 1,
    model: SemanticModel | None = None,
) -> list[Verdict]:
    """Audit every call and return the verdicts in the order of ``calls``.

    Worker processes load the policy from ``policies`` and the semantic model themselves (S8), so
    only calls and verdicts cross process boundaries.
    """
    workers = max(1, min(workers, len(calls) // MIN_CALLS_PER_WORKER))
    if workers == 1:
        policy = load_policies(policies)
        return [audit_call(call, policy, model=model) for call in calls]
    shards: list[list[tuple[int, CallRecord]]] = [[] for _ in range(workers)]
    for index, call in enumerate(calls):
        shards[shard_of(call.call_id, workers)].append((index, call))
    context = multiprocessing.get_context("spawn")
    with context.Pool(workers, initializer=_start_worker, initargs=(policies,)) as pool:
        results = pool.map(_audit_shard, shards)
    verdicts: list[Verdict | None] = [None] * len(calls)
    for shard in results:
        for index, verdict in shard:
            verdicts[index] = verdict
    if any(v is None for v in verdicts):
        raise RuntimeError("a call was not audited")
    return [v for v in verdicts if v is not None]


def _start_worker(policies: Path) -> None:
    global _policy  # one policy per worker process, loaded once
    _policy = load_policies(policies)


def _audit_shard(shard: list[tuple[int, CallRecord]]) -> list[tuple[int, Verdict]]:
    if _policy is None:
        raise RuntimeError("worker was not started")
    return [(index, audit_call(call, _policy, model=_model)) for index, call in shard]
