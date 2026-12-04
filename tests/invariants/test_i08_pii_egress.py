"""I8: no personal identifier leaves the system, not even piece by piece.

``call_id`` is passed through as given, because it is the link back to the call.
"""

import json
import re
from pathlib import Path
from typing import Any

import orjson
import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from callguard.cli import app
from callguard.engine.files import audit_file
from callguard.engine.guard import check_proposed_utterance
from callguard.engine.streaming import StreamingAuditor
from callguard.extract.pii import find_pii, luhn_valid, verhoeff_valid
from callguard.normalize import normalize
from callguard.schema import CallRecord
from support.fixtures import POLICIES, ROOT

pytestmark = pytest.mark.invariants

WORDS = "zero one two three four five six seven eight nine".split()
PASSED_THROUGH = {"call_id", "policy_pack_sha", "model_sha"}


def _completed(payload: str, validator: Any) -> str:
    return next(payload + check for check in "0123456789" if validator(payload + check))


def _digits(length: int, first: str) -> st.SearchStrategy[str]:
    rest = st.text(alphabet="0123456789", min_size=length - 1, max_size=length - 1)
    return st.tuples(st.sampled_from(first), rest).map("".join)


NUMBERS = st.one_of(
    _digits(11, "23456789").map(lambda n: _completed(n, verhoeff_valid)),  # Aadhaar
    _digits(12, "23456789"),  # a mistyped one
    _digits(15, "456").map(lambda n: _completed(n, luhn_valid)),  # card
    _digits(10, "6789"),  # phone
    _digits(14, "123456789"),  # account
)
PANS = st.tuples(
    st.text(alphabet="ABCFGHKLMPRST", min_size=5, max_size=5),
    st.text(alphabet="0123456789", min_size=4, max_size=4),
    st.sampled_from("ABCDEFGH"),
).map("".join)


def _spoken(piece: str) -> str:
    return " ".join(WORDS[int(c)] if c.isdigit() else c for c in piece)


# Ways to write one piece of an identifier down.
STYLES = st.sampled_from(
    [
        lambda piece: piece,
        lambda piece: " ".join(re.findall(r".{1,4}", piece)),
        lambda piece: "-".join(re.findall(r".{1,4}", piece)),
        lambda piece: " ".join(piece),
        _spoken,
    ]
)
INTRODUCTIONS = st.sampled_from(
    ["", "your aadhaar is", "card number", "pan", "account number", "call me on", "ending", "haan"]
)
# Violations without any digits, so that every digit in the evidence would be a leak.
VIOLATIONS = st.sampled_from(
    ["", "you are a liar", "the police will come for you", "OTP bata dijiye", "aap besharam hain"]
)


@st.composite
def leaky_turns(draw: st.DrawFn) -> tuple[list[dict[str, str]], str]:
    """Return turns in which an identifier is said, whole or in pieces, next to violations."""
    identifier = draw(st.one_of(NUMBERS, PANS))
    sizes = draw(st.sampled_from([[99], [4, 99], [8, 99], [4, 4, 99], [5, 99]]))
    turns, rest = [], identifier
    for size in sizes:
        piece, rest = rest[:size], rest[size:]
        if piece:
            said = [draw(INTRODUCTIONS), draw(STYLES)(piece), draw(VIOLATIONS)]
            speaker = draw(st.sampled_from(["agent", "agent", "customer"]))
            turns.append({"speaker": speaker, "text": " ".join(filter(None, said))})
    return turns, identifier


def _strings(value: Any, key: str = "") -> list[tuple[str, str]]:
    """Return every text that a result contains with its key, except what is passed through."""
    if isinstance(value, dict):
        return [pair for k, v in value.items() for pair in _strings(v, k)]
    if isinstance(value, list):
        return [pair for item in value for pair in _strings(item, key)]
    return [(key, value)] if isinstance(value, str) and key not in PASSED_THROUGH else []


def _assert_clean(strings: list[tuple[str, str]], identifier: str) -> None:
    """Check each text alone, and all evidence together for any four digits of the identifier."""
    for _, text in strings:
        assert find_pii(normalize(text)) == []
    evidence = " ".join(text for key, text in strings if key == "evidence")
    letters, digits = identifier[:5], re.sub(r"\D", "", identifier)
    assert letters.isdigit() or letters not in evidence
    said = re.sub(r"\D", "", normalize(evidence).numeric.text)
    assert not any(digits[i : i + 4] in said for i in range(len(digits) - 3)), said


@given(leaky_turns(), st.sampled_from(["collections", "support"]))
def test_results_never_contain_an_identifier(
    tmp_path_factory: pytest.TempPathFactory,
    leak: tuple[list[dict[str, str]], str],
    campaign: str,
) -> None:
    turns, identifier = leak
    call = {"call_id": "C-1", "campaign": campaign, "turns": turns}
    broken = {"call_id": "C-2", "turns": [{"speaker": identifier, "text": identifier}]}
    source = tmp_path_factory.mktemp("i8") / "calls.jsonl"
    source.write_text(f"{json.dumps(call)}\n{json.dumps(broken)}\n{{{identifier}", encoding="utf-8")

    audit_file(source, source.with_name("out.jsonl"), POLICIES)

    lines = source.with_name("out.jsonl").read_bytes().splitlines()
    assert len(lines) == 3
    _assert_clean([pair for line in lines for pair in _strings(orjson.loads(line))], identifier)


@given(leaky_turns())
def test_guard_never_repeats_an_identifier(leak: tuple[list[dict[str, str]], str]) -> None:
    turns, identifier = leak
    call = CallRecord.model_validate({"call_id": "C-1", "turns": turns[:-1]})
    auditor = StreamingAuditor(call, POLICIES)
    for turn in call.turns:
        auditor.on_turn(turn)

    decision = check_proposed_utterance(auditor, turns[-1]["text"])

    _assert_clean(_strings(decision.model_dump(mode="json")), identifier)


def test_command_output_contains_no_identifier(tmp_path: Path) -> None:
    aadhaar = _completed("23412341234", verhoeff_valid)
    source = tmp_path / f"{aadhaar}.jsonl"
    text = f"your aadhaar is {aadhaar}, you are a liar"
    call = {"call_id": "C-1", "turns": [{"speaker": "agent", "text": text}]}
    source.write_text(f"{json.dumps(call)}\n{{{aadhaar}", encoding="utf-8")
    policies = ["--policies", str(ROOT / "policies")]

    for command in (
        ["io", "validate", str(source)],
        ["audit", "--input", str(source), "--out", str(tmp_path / "out.jsonl"), *policies],
        ["guard", "--state", str(source), "--text", text, *policies],
    ):
        assert aadhaar not in CliRunner().invoke(app, command).output
