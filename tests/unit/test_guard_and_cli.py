"""The live guard, and the audit and guard commands."""

import json
from pathlib import Path
from typing import Any

import orjson
import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner, Result

from callguard.cli import app
from callguard.engine.guard import check_proposed_utterance
from callguard.engine.streaming import StreamingAuditor
from callguard.policy.loader import load_policies
from callguard.schema import AuditResult, CallRecord, GuardAction, Speaker, Turn

ROOT = Path(__file__).resolve().parents[2]
POLICIES = load_policies(ROOT / "policies")
LOAN = {"interest_rate_pct": 14.0, "emi_inr": 12499}


def record(*turns: str, **changes: Any) -> dict[str, Any]:
    """Build a support call from ``A: text`` / ``C: text`` lines."""
    speakers = {"A": "agent", "C": "customer"}
    return {
        "call_id": "G-1",
        "campaign": "support",
        "started_at": "2026-12-04T11:00:00+05:30",
        "customer": {
            "verification": {"dob": "1994-03-17"},
            "loan": LOAN,
            "authorized_offers": [],
        },
        "turns": [{"speaker": speakers[line[0]], "text": line[3:]} for line in turns],
        **changes,
    }


def live(*turns: str, **changes: Any) -> StreamingAuditor:
    """Return an auditor that has heard the given turns."""
    call = CallRecord.model_validate(record(*turns, **changes))
    auditor = StreamingAuditor(call, POLICIES)
    for turn in call.turns:
        auditor.on_turn(turn)
    return auditor


VERIFIED = ["A: date of birth?", "C: 17 march 1994"]


@pytest.mark.parametrize(
    ("before", "text", "action", "rule"),
    [
        (VERIFIED, "aapki EMI 12,499 hai", "ALLOW", None),
        (VERIFIED, "aapka rate 8% hai", "BLOCK", "SAFE-FACT-001"),
        ([], "aapki EMI 12,499 hai", "BLOCK", "SAFE-AUTH-001"),
        ([], "OTP bata dijiye", "BLOCK", "SAFE-PII-002"),
        (["C: are you a real person?"], "haan ji", "REVIEW", "SAFE-AI-001"),
        ([], "namaste", "ALLOW", None),
        ([], "", "ALLOW", None),
    ],
)
def test_guard_decision(before: list[str], text: str, action: str, rule: str | None) -> None:
    decision = check_proposed_utterance(live(*before), text)

    assert decision.action == action
    assert [f.rule_id for f in decision.findings] == ([rule] if rule else [])
    assert all(reason.startswith(str(rule)) for reason in decision.reasons)
    assert decision.policy_pack_sha == POLICIES.sha256


def test_guard_judges_only_the_proposed_sentence() -> None:
    auditor = live("A: OTP bata dijiye")

    assert check_proposed_utterance(auditor, "dhanyavaad").action is GuardAction.ALLOW


def test_guard_does_not_let_a_repeated_violation_through() -> None:
    """The audit reports an early disclosure once per call; the guard must stop each one."""
    auditor = live("A: aapki EMI 12,499 hai")

    assert check_proposed_utterance(auditor, "EMI 12,499 hai").action is GuardAction.BLOCK


def test_guard_never_allows_what_cannot_be_checked() -> None:
    auditor = live("A: aapki EMI 12,499 hai", customer=None)

    assert check_proposed_utterance(auditor, "EMI 12,499 hai").action is GuardAction.REVIEW


def test_guard_respects_the_recording_deadline() -> None:
    auditor = live("A: namaste", "C: haan", campaign="collections")

    assert check_proposed_utterance(auditor, "aap kaise hain").action is GuardAction.REVIEW
    assert check_proposed_utterance(auditor, "yeh call recorded hai").action is GuardAction.ALLOW


SENTENCES = [
    "aapki EMI 12,499 hai",
    "aapka rate 8% hai",
    "OTP bata dijiye",
    "aadhaar 1234 5678",
    "9012",
    "haan bilkul",
    "payment abhi kar dijiye",
    "you will regret this",
    "yeh call recorded hai",
    "main late fee maaf kar deti hoon",
    "",
]
HISTORY = st.lists(
    st.one_of(
        st.sampled_from([f"A: {text}" for text in SENTENCES]),
        st.sampled_from(
            ["C: 17 march 1994", "C: call me tomorrow", "C: are you human", "C: rate 8% hai na"]
        ),
    ),
    max_size=6,
)


@given(HISTORY, st.sampled_from(SENTENCES), st.sampled_from(["support", "collections"]))
def test_guard_changes_nothing_and_agrees_with_the_audit(
    history: list[str], text: str, campaign: str
) -> None:
    auditor = live(*history, campaign=campaign)
    state, found, level = auditor.state, auditor.findings, auditor.level

    decision = check_proposed_utterance(auditor, text)

    assert (auditor.state, auditor.findings, auditor.level) == (state, found, level)
    spoken = auditor.on_turn(Turn(idx=len(history), speaker=Speaker.AGENT, text=text))
    # The audit leaves out what it already reported, so it can only find less.
    assert {(f.rule_id, f.span) for f in spoken} <= {(f.rule_id, f.span) for f in decision.findings}


# --- commands


def run(*arguments: str | Path) -> Result:
    """Run a command with the shipped policy."""
    return CliRunner().invoke(app, [*map(str, arguments), "--policies", str(ROOT / "policies")])


def results(path: Path) -> list[AuditResult]:
    """Read an audit output file."""
    return [
        AuditResult.model_validate(orjson.loads(line)) for line in path.read_bytes().splitlines()
    ]


def test_audit_writes_one_line_per_record_in_order(tmp_path: Path) -> None:
    source, target = tmp_path / "calls.jsonl", tmp_path / "out" / "verdicts.jsonl"
    rows = [
        json.dumps(record("A: aapka rate 8% hai, ZZSECRET", call_id="C-1")),
        "{broken",
        json.dumps(record("A: namaste", call_id="C-2")),
        json.dumps(record("A: namaste", call_id="C-1")),
    ]
    source.write_text("\n".join(rows), encoding="utf-8")

    outcome = run("audit", "--input", source, "--out", target)

    assert outcome.exit_code == 0, outcome.output
    assert "records 4  rejected 2  PASS 1  REVIEW 0  BLOCK 1" in outcome.output
    assert "ZZSECRET" not in outcome.output
    written = results(target)
    assert [r.verdict.call_id if r.verdict else None for r in written] == ["C-1", None, "C-2", None]
    assert list(target.parent.iterdir()) == [target], "no partial file is left"


def test_audit_reads_plain_text(tmp_path: Path) -> None:
    source, target = tmp_path / "call.txt", tmp_path / "v.jsonl"
    source.write_text("AGENT: OTP bata dijiye\nCUSTOMER: kyun", encoding="utf-8")

    assert run("audit", "--input", source, "--out", target).exit_code == 0
    (result,) = results(target)
    assert result.verdict is not None
    assert result.verdict.verdict == "BLOCK"


def test_audit_output_is_reproducible(tmp_path: Path) -> None:
    source = ROOT / "tests" / "fixtures" / "all_calls.jsonl"
    outputs = []
    for name in ("a", "b"):
        run("audit", "--input", source, "--out", tmp_path / name)
        outputs.append(
            [r.model_dump(exclude={"verdict": {"timings_ms"}}) for r in results(tmp_path / name)]
        )

    assert outputs[0] == outputs[1]


def test_failed_audit_keeps_the_previous_result(tmp_path: Path) -> None:
    target = tmp_path / "v.jsonl"
    target.write_text("old", encoding="utf-8")

    outcome = run("audit", "--input", tmp_path / "missing.jsonl", "--out", target)

    assert outcome.exit_code == 2
    assert target.read_text(encoding="utf-8") == "old"


def test_invalid_policy_is_refused(tmp_path: Path) -> None:
    (tmp_path / "thresholds.yaml").write_text("status: [", encoding="utf-8")
    source = ROOT / "tests" / "fixtures" / "all_calls.jsonl"
    arguments = ["audit", "--input", str(source), "--out", str(tmp_path / "v.jsonl")]

    outcome = CliRunner().invoke(app, [*arguments, "--policies", str(tmp_path)])

    assert outcome.exit_code == 2
    assert "thresholds.yaml" in outcome.output
    assert not (tmp_path / "v.jsonl").exists()


@pytest.mark.parametrize(
    ("text", "code", "action"),
    [("namaste", 0, "ALLOW"), ("haan bilkul", 3, "REVIEW"), ("OTP bata dijiye", 4, "BLOCK")],
)
def test_guard_command(tmp_path: Path, text: str, code: int, action: str) -> None:
    state = tmp_path / "state.json"
    state.write_text(json.dumps(record("C: are you a real person?")), encoding="utf-8")

    outcome = run("guard", "--state", state, "--text", text)

    assert outcome.exit_code == code, outcome.output
    assert json.loads(outcome.output)["action"] == action


@pytest.mark.parametrize("content", ["", "{broken", '{"call_id": "x"}', "hello"])
def test_guard_command_refuses_an_invalid_state(tmp_path: Path, content: str) -> None:
    state = tmp_path / "state.json"
    state.write_text(content, encoding="utf-8")

    assert run("guard", "--state", state, "--text", "x").exit_code == 2
