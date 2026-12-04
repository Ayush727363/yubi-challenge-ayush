"""I6: judging a call turn by turn gives the same verdict as judging it afterwards."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.engine.state import uses_platform_auth
from callguard.engine.streaming import StreamingAuditor
from callguard.io import parse_json_line
from callguard.schema import CallRecord, Turn, Verdict
from support.calls import calls, identity_calls, without_timings
from support.fixtures import POLICIES

pytestmark = pytest.mark.invariants


def judge_live(call: CallRecord) -> Verdict:
    """Feed a call as it would happen: metadata first, then turns, and events when they occur.

    Like a real integration, it knows from the start whether the platform reports identity checks.
    """
    header = call.model_copy(update={"turns": (), "events": None})
    auditor = StreamingAuditor(header, POLICIES, platform_auth=uses_platform_auth(call))
    waiting = list(call.events or ())
    for turn in call.turns:
        for event in [event for event in waiting if (event.at_turn or 0) <= turn.idx]:
            auditor.add_event(event)
            waiting.remove(event)
        auditor.on_turn(Turn.model_validate_json(turn.model_dump_json()))
    return auditor.finalize()


@given(st.one_of(calls(), identity_calls(), identity_calls()))
def test_live_equals_batch(call: CallRecord) -> None:
    assert without_timings(judge_live(call)) == without_timings(audit_call(call, POLICIES))


@given(calls())
def test_reading_the_call_from_a_file_changes_nothing(call: CallRecord) -> None:
    read = parse_json_line(call.model_dump_json().encode(), 1)

    assert isinstance(read, CallRecord)
    assert without_timings(audit_call(read, POLICIES)) == without_timings(
        audit_call(call, POLICIES)
    )


@given(calls("C-1"), calls("C-2"), st.randoms(use_true_random=False))
def test_calls_at_the_same_time_do_not_influence_each_other(first, second, random) -> None:  # noqa: ANN001
    auditors = {call.call_id: StreamingAuditor(call, POLICIES) for call in (first, second)}
    waiting = {call.call_id: list(call.turns) for call in (first, second)}
    while any(waiting.values()):
        call_id = random.choice([name for name, turns in waiting.items() if turns])
        auditors[call_id].on_turn(waiting[call_id].pop(0))

    for call in (first, second):
        live = auditors[call.call_id].finalize()
        assert without_timings(live) == without_timings(audit_call(call, POLICIES))
