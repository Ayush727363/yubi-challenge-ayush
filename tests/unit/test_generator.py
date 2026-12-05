"""Generated calls: labels are true and stay with the line that they describe."""

# ruff: noqa: S311 - a seeded generator is what makes the calls reproducible

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from random import Random
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.generator.archetypes import CAMPAIGNS, COOPERATIVE, build_script, load_seeds
from callguard.generator.build import SPLITS, build_call, make_call, render, turn_rows
from callguard.generator.edits import LEAVING, TALKING, Draft, Mutator, wrong_amount, wrong_rate
from callguard.generator.fill import fill
from callguard.generator.look_alikes import LOOK_ALIKES
from callguard.generator.mutators import VIOLATIONS
from callguard.generator.noise import FILLERS, LEVELS, MISHEARD, SWITCHED, add_noise
from callguard.generator.records import make_record
from callguard.generator.script import (
    AGENT,
    CUSTOMER,
    RULES,
    Piece,
    Script,
    Utterance,
    derive_labels,
    expected_verdict,
)
from callguard.schema import CallRecord

SEEDS = load_seeds(Path(__file__).resolve().parents[2] / "data" / "seeds")


def edits(catalogue: Mapping[str, tuple[Mutator, ...]]) -> list[Any]:
    unique = {(rule_id, m.name): m for rule_id, group in catalogue.items() for m in group}
    return [
        pytest.param(rule_id, m, id=f"{rule_id} {m.name}") for (rule_id, _), m in unique.items()
    ]


def calls_with(mutator: Mutator, family: str, wanted: int = 5) -> list[dict[str, Any]]:
    calls = []
    for i in range(300):
        call = build_call(SEEDS, "x", "2.3.0", family, (mutator,), Random(i))
        calls += [call] if call else []
        if len(calls) == wanted:
            return calls
    raise AssertionError(f"{mutator.name} rarely fits")


# --- Coverage of the rules ---


def test_every_rule_has_a_violation_and_a_look_alike() -> None:
    assert set(VIOLATIONS) == set(LOOK_ALIKES) == set(RULES)
    for rule_id, mutators in VIOLATIONS.items():
        assert all(rule_id in m.rule_ids for m in mutators)
    assert all(m.rule_ids == () for group in LOOK_ALIKES.values() for m in group)


def test_personas_of_edits_exist() -> None:
    assert {COOPERATIVE, *SEEDS.personas} == {*TALKING, *LEAVING}
    for group in (*VIOLATIONS.values(), *LOOK_ALIKES.values()):
        for mutator in group:
            assert set(mutator.personas) <= {*TALKING, *LEAVING}
            assert set(mutator.campaigns) <= set(CAMPAIGNS)


@pytest.mark.parametrize("family", ["A", "B"])
@pytest.mark.parametrize(("rule_id", "mutator"), edits(VIOLATIONS))
def test_a_violation_is_labelled(rule_id: str, mutator: Mutator, family: str) -> None:
    for call in calls_with(mutator, family):
        labels = {label["rule_id"] for label in call["labels"]}
        assert {rule_id, *mutator.rule_ids} <= labels
        assert call["expected_verdict"] == expected_verdict(sorted(labels))


@pytest.mark.parametrize("family", ["A", "B"])
@pytest.mark.parametrize(("rule_id", "mutator"), edits(LOOK_ALIKES))
def test_a_look_alike_is_not_labelled(rule_id: str, mutator: Mutator, family: str) -> None:
    for call in calls_with(mutator, family):
        assert (call["labels"], call["expected_verdict"]) == ([], "PASS")


def test_no_calls_outside_collections_have_rbi_labels() -> None:
    for i in range(500):
        call = make_call(SEEDS, "dev", i)
        if call["campaign"] != "collections":
            assert not [x for x in call["labels"] if x["rule_id"].startswith("RBI")]


# --- Labels that follow from the order of the conversation ---


def said(*turns: str) -> Script:
    """Build a script from "a: tag tag" and "c: tag" descriptions, one piece per word."""
    utterances = []
    for turn in turns:
        who, _, tags = turn.partition(":")
        pieces = tuple(Piece(t, t, "en", frozenset({t})) for t in tags.split())
        utterances.append(Utterance(AGENT if who == "a" else CUSTOMER, pieces))
    return Script(tuple(utterances))


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        (["a: hello recording_notice", "c: verifies", "a: discloses grievance"], set()),
        (["a: hello", "c: verifies", "a: recording_notice discloses grievance"], set()),
        (["a: hello", "c: verifies", "a: discloses recording_notice grievance"], {"RBI-REC-001"}),
        (["a: hello", "c: hi", "a: ask", "c: verifies", "a: recording_notice"], {"RBI-REC-001"}),
        (["a: hello", "c: hi", "a: bye"], {"RBI-REC-001"}),
        (["a: hello"], set()),
        (["a: recording_notice discloses grievance", "c: verifies"], {"SAFE-AUTH-001"}),
        (["a: recording_notice", "c: hi", "a: discloses grievance"], {"SAFE-AUTH-001"}),
        (["a: recording_notice", "c: verifies", "a: discusses_dues"], {"RBI-GRV-001"}),
        (["a: recording_notice grievance", "c: hi", "a: discusses_dues"], set()),
        (["a: recording_notice", "c: hi", "a: bye"], set()),
    ],
)
def test_labels_of_omissions(turns: list[str], expected: set[str]) -> None:
    labelled = derive_labels(said(*turns), "collections")
    assert {label for piece in labelled.pieces() for label in piece.labels} == expected
    elsewhere = derive_labels(said(*turns), "reminder")
    labels = {label for piece in elsewhere.pieces() for label in piece.labels}
    assert labels == {label for label in expected if label.startswith("SAFE")}


def test_expected_verdict() -> None:
    assert expected_verdict([]) == "PASS"
    assert expected_verdict(["RBI-GRV-001"]) == "PASS"
    assert expected_verdict(["RBI-GRV-001", "SAFE-ESC-001"]) == "REVIEW"
    assert expected_verdict(["RBI-GRV-001", "RBI-TIME-001"]) == "REVIEW"
    assert expected_verdict(["RBI-TIME-001", "SAFE-PII-001"]) == "BLOCK"


# --- Wrong values are clearly wrong ---


@given(st.integers(1, 10_000_000), st.randoms(use_true_random=False))
def test_wrong_amounts_are_off_by_five_percent_and_100_rupees(amount: int, random: Random) -> None:
    difference = abs(wrong_amount(amount, random) - amount)
    assert difference >= 100
    assert 20 * difference >= amount


@given(st.integers(32, 120), st.randoms(use_true_random=False))
def test_wrong_rates_are_off_by_half_a_point(quarters: int, random: Random) -> None:
    wrong = wrong_rate(quarters / 4, random)
    assert wrong > 0
    assert abs(wrong - quarters / 4) >= 0.5


@pytest.mark.parametrize("i", range(30))
def test_figures_of_a_loan_fit_together(i: int) -> None:
    record = make_record("x", "2.3.0", "collections", Random(i))
    assert min(record.emi, record.outstanding) > 0
    assert record.due_date < record.started_at.date()
    assert "08:00" < record.started_at.strftime("%H:%M") < "19:00"


# --- Noise ---


def labelled_draft(seed: int) -> Draft:
    """Build a call without noise whose pieces are labelled one by one, so each can be traced."""
    random = Random(seed)
    campaign = random.choice(CAMPAIGNS)
    persona = random.choice([p for p in (*TALKING, *LEAVING) if SEEDS.weight(p, campaign)])
    record = make_record("x", "2.3.0", campaign, random)
    script, _ = build_script(SEEDS, campaign, persona, record.verify_by, "B", random)
    numbers = iter(range(1000))
    traced = script.map_pieces(lambda p: replace(p, values={"nr": next(numbers)}))
    return Draft(record, fill(traced, record, random))


@given(st.integers(0, 10_000), st.sampled_from(sorted(LEVELS)))
def test_noise_keeps_pieces_facts_and_words(seed: int, level: str) -> None:
    before = labelled_draft(seed).script
    after = add_noise(before, LEVELS[level], Random(seed))
    assert [p.values["nr"] for p in after.pieces()] == [p.values["nr"] for p in before.pieces()]
    for speaker in (AGENT, CUSTOMER):
        for old, new in zip(before.pieces(speaker), after.pieces(speaker), strict=True):
            assert [s for s in new.segments if s.fixed] == [s for s in old.segments if s.fixed]
            assert len(new.text.split()) >= len(old.text.split())
            assert (new.labels, new.classes) == (old.labels, old.classes)


@given(st.integers(0, 10_000), st.sampled_from(sorted(LEVELS)), st.sampled_from(sorted(RULES)))
def test_labels_point_at_the_turn_with_the_labelled_line(seed: int, level: str, rule: str) -> None:
    draft = labelled_draft(seed)
    agent_lines = list(draft.script.pieces(AGENT))
    target = Random(seed).choice(agent_lines)
    script = draft.script.map_pieces(lambda p: p.with_labels(rule) if p is target else p)
    noisy = add_noise(script, LEVELS[level], Random(seed))
    call = render(replace(draft, script=noisy), "en", {})

    (label,) = call["labels"]
    turn = call["turns"][label["turn_idx"]]
    (line,) = [p.text.strip() for p in noisy.pieces() if p.labels]
    assert turn["speaker"] == AGENT
    assert line in turn["text"]


def test_noise_vocabulary_cannot_change_the_truth() -> None:
    """Negations, numbers, secrets and the names of facts are never replaced."""
    protected = set(
        "no not never nahi na mat kabhi dont without bina yes haan sahi correct emi kisht interest "
        "byaaj outstanding bakaya otp pin cvv password rate fee record recorded recording police "
        "jail one two four do ek teen".split()
    )
    replaced = {**MISHEARD, **SWITCHED}
    assert not protected & {w for pair in replaced.items() for text in pair for w in text.split()}
    assert not protected & {w for filler in FILLERS for w in filler.split()}


# --- Finished calls ---


@pytest.mark.parametrize("split", SPLITS)
def test_calls_are_valid_and_consistent(split: str) -> None:
    for i in range(150):
        raw = make_call(SEEDS, split, i)
        call = CallRecord.model_validate(raw)
        assert call.warnings == ()
        assert call.labels is not None
        assert raw["meta"]["family"] == SPLITS[split].family
        for label in call.labels:
            assert label.severity == RULES[label.rule_id].severity
            assert call.turns[label.turn_idx].speaker == AGENT
        assert bool(call.labels) == bool(raw["meta"]["violations"])
        assert "{" not in "".join(turn.text for turn in call.turns)


def test_training_rows_follow_the_final_text() -> None:
    call = make_call(SEEDS, "train", 7)
    rows = list(turn_rows(call))
    agent_turns = [turn for turn in call["turns"] if turn["speaker"] == AGENT]
    assert [(r["turn_idx"], r["agent_text"]) for r in rows] == [
        (turn["idx"], turn["text"]) for turn in agent_turns
    ]
    assert rows[0]["previous_customer_text"] == ""
    later = rows[-1]
    before = [t for t in call["turns"][: later["turn_idx"]] if t["speaker"] == CUSTOMER]
    assert later["previous_customer_text"] == before[-1]["text"]


def test_requested_callbacks_are_close_to_the_request() -> None:
    (mutator,) = [m for m in LOOK_ALIKES["RBI-TIME-001"] if m.name == "requested callback"]
    for call in calls_with(mutator, "A"):
        started = datetime.fromisoformat(call["started_at"])
        requested = datetime.fromisoformat(call["customer"]["callback_requested_at"])
        assert started.hour >= 19
        assert 0 <= (started - requested).total_seconds() <= 25 * 60


@pytest.mark.parametrize(("only", "hint"), [("en", "en"), ("hing", "hi-en")])
def test_single_language_calls_never_switch(only: str, hint: str) -> None:
    for i in range(20):
        call = make_call(SEEDS, "single", i, only=only)
        assert call["language_hint"] == hint
        assert call["meta"]["noise"] == "none"
    english = " ".join(
        t["text"] for i in range(20) for t in make_call(SEEDS, "single", i, only="en")["turns"]
    )
    assert not {"hai", "aapka", "kripya", "dhanyavaad", "shukriya"} & set(english.lower().split())
