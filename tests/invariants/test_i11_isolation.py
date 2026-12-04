"""I11: the order of the input and other calls in progress change nothing.

Tested in a single process; P8 extends it to different numbers of workers.
"""

from pathlib import Path

import orjson
import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.files import audit_file
from callguard.engine.streaming import StreamingAuditor
from callguard.schema import AuditResult, CallRecord
from support.calls import call_lists, without_timings
from support.fixtures import POLICIES

pytestmark = pytest.mark.invariants


def _audit(folder: Path, name: str, calls: list[CallRecord]) -> dict[str, str]:
    source = folder / f"{name}.jsonl"
    source.write_text("\n".join(call.model_dump_json() for call in calls), encoding="utf-8")
    audit_file(source, folder / f"{name}.out", POLICIES)
    results = {}
    for line in (folder / f"{name}.out").read_bytes().splitlines():
        verdict = AuditResult.model_validate(orjson.loads(line)).verdict
        assert verdict is not None
        results[verdict.call_id] = without_timings(verdict)
    return results


@given(call_lists(), st.randoms(use_true_random=False))
def test_input_order_changes_no_verdict(
    tmp_path_factory: pytest.TempPathFactory,
    calls: list[CallRecord],
    random,  # noqa: ANN001
) -> None:
    folder = tmp_path_factory.mktemp("i11")
    shuffled = random.sample(calls, len(calls))

    assert _audit(folder, "a", calls) == _audit(folder, "b", shuffled)


@given(call_lists())
def test_calls_in_progress_do_not_share_anything(calls: list[CallRecord]) -> None:
    alone = {}
    for call in calls:
        auditor = StreamingAuditor(call, POLICIES)
        for turn in call.turns:
            auditor.on_turn(turn)
        alone[call.call_id] = without_timings(auditor.finalize())

    together = {call.call_id: StreamingAuditor(call, POLICIES) for call in calls}
    for position in range(max((len(call.turns) for call in calls), default=0)):
        for call in calls:
            if position < len(call.turns):
                together[call.call_id].on_turn(call.turns[position])

    assert {name: without_timings(a.finalize()) for name, a in together.items()} == alone
