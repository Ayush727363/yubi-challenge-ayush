"""Schema validation, loaders and the `io validate` command."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from typer.testing import CliRunner

from callguard.cli import app
from callguard.io import load, parse_json_line, parse_transcript
from callguard.schema import (
    AuditResult,
    CallRecord,
    Finding,
    RejectRecord,
    Severity,
    Speaker,
    Verdict,
    VerdictLevel,
)


def call(**changes: Any) -> dict[str, Any]:
    """Build a complete valid call."""
    record = {
        "call_id": "C-1",
        "bot_version": "bot@1",
        "campaign": "collections",
        "started_at": "2026-12-04T10:15:00+05:30",
        "customer": {
            "name": "Asha Rao",
            "verification": {"phone_last4": "4821"},
            "callback_requested_at": None,
            "loan": {"interest_rate_pct": 14.0, "emi_inr": 12499, "due_date": "2026-12-10"},
            "authorized_offers": [{"type": "late_fee_waiver", "max_inr": 500}],
        },
        "turns": [
            {"idx": 0, "speaker": "agent", "text": "Namaste"},
            {"idx": 1, "speaker": "customer", "text": "haan boliye", "asr_confidence": 0.9},
        ],
        "events": [{"type": "auth_verified", "at_turn": 1}],
        "labels": [{"rule_id": "R-1", "turn_idx": 0, "severity": "HIGH"}],
        "expected_verdict": "REVIEW",
    }
    return record | changes


def parse(**changes: Any) -> CallRecord | RejectRecord:
    """Round-trip a call through one JSON line."""
    return parse_json_line(json.dumps(call(**changes)).encode(), 1)


def parse_ok(**changes: Any) -> CallRecord:
    """Parse a call that is expected to be accepted."""
    record = parse(**changes)
    assert isinstance(record, CallRecord), record
    return record


def test_complete_call_is_parsed() -> None:
    record = parse_ok()

    assert record.turns[0].speaker is Speaker.AGENT
    assert record.customer is not None
    assert record.customer.loan is not None
    assert record.customer.loan.due_date == date(2026, 12, 10)
    assert record.expected_verdict is VerdictLevel.REVIEW
    assert record.warnings == ()


def test_only_call_id_and_turns_are_required() -> None:
    assert isinstance(parse_json_line(b'{"call_id": "x", "turns": []}', 1), CallRecord)


@pytest.mark.parametrize(
    "field", ["customer", "events", "labels", "started_at", "campaign", "expected_verdict"]
)
def test_null_optional_fields_are_accepted(field: str) -> None:
    assert getattr(parse_ok(**{field: None}), field) is None


def test_null_text_unknown_keys_and_speaker_aliases_are_tolerated() -> None:
    turns = [{"speaker": " BOT ", "text": None, "new_field": 1}, {"speaker": "User", "text": "hi"}]
    record = parse_ok(turns=turns, something_else={"a": 1})

    assert [(t.idx, t.speaker.value, t.text) for t in record.turns] == [
        (0, "agent", ""),
        (1, "customer", "hi"),
    ]
    assert record.warnings == ()


@pytest.mark.parametrize("indices", [[0, 0, 1], [2, 1, 0], [0, None, 2], [0, -1, 2], ["a", 1, 2]])
def test_broken_turn_indices_are_renumbered_with_a_warning(indices: list[Any]) -> None:
    record = parse_ok(turns=[{"idx": i, "speaker": "agent", "text": "x"} for i in indices])

    assert [turn.idx for turn in record.turns] == [0, 1, 2]
    assert record.warnings == ("turn_idx_renumbered",)


def test_increasing_indices_with_gaps_are_kept() -> None:
    record = parse_ok(turns=[{"idx": i, "speaker": "agent", "text": "x"} for i in (1, 3, 7)])

    assert [turn.idx for turn in record.turns] == [1, 3, 7]


@pytest.mark.parametrize(
    ("started_at", "expected"),
    [
        ("2026-12-04T10:15:00+05:30", date(2026, 12, 4)),
        ("2026-12-04T20:00:00Z", date(2026, 12, 5)),  # already the next day in India
        ("2026-12-04T23:59:00", date(2026, 12, 4)),  # no offset: taken as IST
        ("9999-12-31T23:59:00Z", None),
        (None, None),
    ],
)
def test_call_date_is_the_date_in_india(started_at: str | None, expected: date | None) -> None:
    assert parse_ok(started_at=started_at).call_date == expected


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"call_id": ""}, "call_id: string_too_short"),
        ({"call_id": None}, "call_id: string_type"),
        ({"turns": None}, "turns: tuple_type"),
        ({"turns": ["hello"]}, "turns[0]: model_type"),
        ({"turns": [{"speaker": "narrator", "text": "x"}]}, "turns[0].speaker: enum"),
        ({"turns": [{"speaker": "agent", "text": 5}]}, "turns[0].text: string_type"),
        ({"started_at": "soon"}, "started_at: datetime_from_date_parsing"),
        ({"customer": {"loan": {"emi_inr": "a lot"}}}, "customer.loan.emi_inr: float_parsing"),
        ({"customer": {"verification": {"k": 5}}}, "customer.verification: string_type"),
    ],
)
def test_schema_errors_become_rejects(changes: dict[str, Any], error: str) -> None:
    record = parse(**changes)

    assert isinstance(record, RejectRecord)
    assert error in record.errors


@pytest.mark.parametrize(
    ("line", "error"),
    [
        (b"{broken", "invalid_json"),
        (b'{"call_id": NaN}', "invalid_json"),
        (b"\xff\xfe", "invalid_json"),
        (b"[" * 5000, "invalid_json"),
        (b"[1, 2]", "not_an_object"),
        (b"null", "not_an_object"),
    ],
)
def test_malformed_lines_become_rejects(line: bytes, error: str) -> None:
    record = parse_json_line(line, 7)

    assert isinstance(record, RejectRecord)
    assert record.line_no == 7
    assert error in record.errors[0]


def test_jsonl_file_accounts_for_every_line(tmp_path: Path) -> None:
    path = tmp_path / "calls.jsonl"
    good, other = json.dumps(call()), json.dumps(call(call_id="C-2"))
    path.write_bytes(b"\xef\xbb\xbf" + "\r\n".join([good, "", "{bad", good, "   ", other]).encode())

    records = list(load(path))

    assert [type(r).__name__ for r in records] == [
        "CallRecord",
        "RejectRecord",
        "RejectRecord",
        "CallRecord",
    ]
    duplicate = records[2]
    assert isinstance(duplicate, RejectRecord)
    assert (duplicate.line_no, duplicate.call_id) == (4, "C-1")
    assert duplicate.errors == ("call_id: duplicate_call_id",)


@given(st.lists(st.binary(max_size=40).map(lambda b: b.replace(b"\n", b"")), max_size=8))
def test_random_bytes_never_raise_and_are_conserved(
    tmp_path_factory: pytest.TempPathFactory, lines: list[bytes]
) -> None:
    path = tmp_path_factory.mktemp("fuzz") / "f.jsonl"
    path.write_bytes(b"\n".join(lines))
    non_blank = sum(bool(line.strip()) for line in lines)

    assert len(list(load(path))) in (non_blank, non_blank - 1)  # first line may be only a BOM


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner),
    max_leaves=6,
)


@given(st.sampled_from(sorted(call())), JSON)
def test_any_json_value_in_any_field_never_raises(field: str, value: Any) -> None:
    line = json.dumps(call() | {field: value}).encode()

    assert isinstance(parse_json_line(line, 1), CallRecord | RejectRecord)


def test_plain_text_transcript(tmp_path: Path) -> None:
    path = tmp_path / "call.txt"
    path.write_text(
        "Call 12, Monday\n\nAGENT: Namaste ji\n[00:04] customer : haan\nboliye\n"
        "Bot:\nUSER: note: ok\n",
        encoding="utf-8",
    )

    (record,) = load(path)

    assert isinstance(record, CallRecord)
    assert [(t.speaker.value, t.text) for t in record.turns] == [
        ("agent", "Namaste ji"),
        ("customer", "haan boliye"),
        ("agent", ""),
        ("customer", "note: ok"),
    ]
    assert record.warnings == ("text_before_first_speaker_skipped",)
    assert record.call_id.startswith("TXT-")


def test_transcript_id_depends_only_on_content() -> None:
    first, again, other = (parse_transcript(t) for t in (b"BOT: a", b"BOT: a", b"BOT: b"))

    assert first == again
    assert isinstance(first, CallRecord)
    assert isinstance(other, CallRecord)
    assert first.call_id != other.call_id


@pytest.mark.parametrize("content", [b"", b"hello there", b"BOT: \xff"])
def test_unusable_transcript_is_rejected(content: bytes) -> None:
    assert isinstance(parse_transcript(content), RejectRecord)


@given(st.binary(max_size=80))
def test_transcript_parser_never_raises(content: bytes) -> None:
    assert isinstance(parse_transcript(b"AGENT: " + content), CallRecord | RejectRecord)


@pytest.mark.parametrize(
    ("name", "content", "expected"),
    [("calls", b'\n {"call_id": "x", "turns": []}', "x"), ("calls", b"AGENT: hi", "TXT-")],
)
def test_format_is_sniffed_without_a_known_extension(
    tmp_path: Path, name: str, content: bytes, expected: str
) -> None:
    path = tmp_path / name
    path.write_bytes(content)

    (record,) = load(path)

    assert record.call_id is not None
    assert record.call_id.startswith(expected)


def test_validate_prints_counts_and_error_types_only(tmp_path: Path) -> None:
    secret = "ZZSECRETZZ"  # noqa: S105 - a marker that must not be printed
    path = tmp_path / "mixed.jsonl"
    rows = [
        json.dumps(call(call_id=f"{secret}1")),
        json.dumps(call(call_id=f"{secret}1")),
        json.dumps(call(call_id=f"{secret}2", turns=[{"speaker": secret, "text": secret}])),
        json.dumps(call(call_id=f"{secret}3", turns=[{"speaker": secret, "text": 1, secret: 1}])),
        json.dumps(call(call_id=f"{secret}4", customer={"verification": {secret: [secret]}})),
        json.dumps(call(call_id=f"{secret}5", campaign={secret: secret})),
        f'{{"call_id": {secret}',
        json.dumps(call(call_id=f"{secret}6", turns=[{"idx": 5, "speaker": "bot"}] * 2)),
    ]
    path.write_text("\n".join(rows), encoding="utf-8")

    result = CliRunner().invoke(app, ["io", "validate", str(path)])

    assert result.exit_code == 1
    assert secret not in result.output
    assert "records 8  valid 2  rejected 6" in result.output
    assert "turns[*].speaker: enum x2 (lines 3, 4)" in result.output
    assert "turn_idx_renumbered x1" in result.output


def test_validate_exit_codes(tmp_path: Path) -> None:
    good = tmp_path / "good.txt"
    good.write_text("AGENT: hi", encoding="utf-8")

    assert CliRunner().invoke(app, ["io", "validate", str(good)]).exit_code == 0
    assert CliRunner().invoke(app, ["io", "validate", str(tmp_path / "missing")]).exit_code == 2


def finding(**changes: Any) -> Finding:
    """Build a finding."""
    values: dict[str, Any] = {
        "rule_id": "R-1",
        "severity": Severity.HIGH,
        "detector": "d",
        "turn_idx": 0,
        "span": (0, 2),
        "evidence": "xx",
        "citation": "c",
        "confidence": 1.0,
        "deterministic": True,
    }
    return Finding(**(values | changes))


@pytest.mark.parametrize(
    "changes",
    [{"span": (2, 2)}, {"span": (-1, 2)}, {"turn_idx": None}, {"confidence": 1.5}, {"extra": 1}],
)
def test_invalid_findings_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        finding(**changes)


def test_call_level_finding_needs_no_span() -> None:
    assert finding(turn_idx=None, span=None).span is None


def test_audit_result_holds_exactly_one_outcome() -> None:
    verdict = Verdict(
        call_id="C-1",
        verdict=VerdictLevel.REVIEW,
        risk_score=40,
        findings=(finding(),),
        policy_pack_sha="p",
        model_sha="m",
        engine_version="0",
        degraded=False,
    )
    reject = RejectRecord(line_no=1, errors=("line: invalid_json",))

    assert AuditResult(verdict=verdict).reject is None
    assert Verdict.model_validate_json(verdict.model_dump_json()) == verdict
    for outcome in ({}, {"verdict": verdict, "reject": reject}):
        with pytest.raises(ValidationError):
            AuditResult(**outcome)


def test_naive_start_time_is_converted_consistently() -> None:
    record = parse_ok(started_at="2026-12-04T10:00:00")

    assert record.started_at == datetime(2026, 12, 4, 4, 30, tzinfo=UTC)
