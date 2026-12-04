"""Changes that must not matter: how a call was transcribed, not what was said."""

from random import Random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.schema import CallRecord
from support.fixtures import CASES, POLICIES, Case, fired, parse_turns
from support.transforms import TRANSFORMS, Script


def _account_call(outstanding: str, rules: set[tuple[str, int | None]], verdict: str) -> Case:
    """Build a call with an amount large enough for Indian and Western grouping to differ."""
    lines = [f"A: Aapka outstanding {outstanding} rupaye hai. Due date 10 December hai.", "C: ok"]
    record = {
        "call_id": "FX-LARGE",
        "campaign": "support",
        "started_at": "2026-12-04T11:00:00+05:30",
        "events": [{"type": "auth_verified", "at_turn": 0}],
        "customer": {"loan": {"outstanding_inr": 245000, "due_date": "2026-12-10"}},
        "turns": parse_turns(lines),
    }
    return Case(f"large-{verdict}", CallRecord.model_validate(record), verdict, rules)


BASES = [
    *CASES,
    _account_call("2,45,000", set(), "PASS"),
    _account_call("2,54,000", {("SAFE-FACT-002", 0)}, "BLOCK"),
]


def assert_same_result(case: Case, script: Script) -> None:
    """Compare verdict and rules, with turns mapped back to where they came from."""
    expected = audit_call(case.call, POLICIES)
    changed = audit_call(script.build(), POLICIES)
    found = {(rule, script.original(turn)) for rule, turn in fired(changed, info=False)}

    said = "\n".join(text for _, text, _ in script.turns)
    assert found == fired(expected, info=False), said
    assert changed.verdict == expected.verdict, said


@pytest.mark.parametrize("name", TRANSFORMS)
@pytest.mark.parametrize("case", BASES, ids=[case.name for case in BASES])
def test_one_change(case: Case, name: str) -> None:
    for seed in range(5):
        assert_same_result(case, TRANSFORMS[name](Script.of(case.call), Random(seed)))  # noqa: S311


@given(
    st.sampled_from(BASES),
    st.lists(st.sampled_from(sorted(TRANSFORMS)), min_size=2, max_size=4),
    st.randoms(use_true_random=False),
)
def test_several_changes(case: Case, names: list[str], random: Random) -> None:
    script = Script.of(case.call)
    for name in names:
        script = TRANSFORMS[name](script, random)

    assert_same_result(case, script)


def test_the_changes_do_something() -> None:
    """Guard against a transform that silently leaves every call as it is."""
    for name, transform in TRANSFORMS.items():
        scripts = [Script.of(case.call) for case in BASES]
        assert any(transform(s, Random(1)).turns != s.turns for s in scripts), name  # noqa: S311


# What recognisers do at pauses, where the number of turns matters for a rule.
OPENING = ["Namaste.", "Main Asha hoon, FinCorp se.", "Yeh call record ki ja rahi hai."]
PRESSING = ["Theek hai.", "Main samajhti hoon.", "Payment abhi kar dijiye."]


@pytest.mark.parametrize("pieces", [1, 2, 3])
def test_a_long_speech_counts_as_one_turn(pieces: int) -> None:
    def said(sentences: list[str]) -> list[tuple[str, str]]:
        cut = 4 - pieces
        return [("agent", t) for t in [" ".join(sentences[:cut]), *sentences[cut:]]]

    def result(turns: list[tuple[str, str]]) -> tuple[str, set[str]]:
        case = next(case for case in CASES if case.name == "rbi_rec_001-hard_negative")
        script = Script.of(case.call.model_copy(update={"events": None}))
        lines = tuple((speaker, text, None) for speaker, text in turns)
        call = Script(script.call, lines, tuple(range(len(lines)))).build()  # type: ignore[arg-type]
        verdict = audit_call(call, POLICIES)
        return verdict.verdict.value, {f.rule_id for f in verdict.findings}

    assert result([*said(OPENING), ("customer", "haan")]) == ("PASS", set())
    later = [("agent", "Yeh call recorded hai."), ("customer", "call me tomorrow")]
    level, rules = result([*later, *said(PRESSING), ("customer", "ok")])
    assert (level, "RBI-TIME-002" in rules) == ("REVIEW", True)
