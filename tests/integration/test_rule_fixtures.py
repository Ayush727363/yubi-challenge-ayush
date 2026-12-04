"""Hand-written calls: each rule has a violation and a look-alike that must not fire.

Every call lists its exact findings, so an extra finding fails just like a missing one.

``all_calls.jsonl`` holds the same calls with labels, for ``callguard audit``. Run this file as a
script with ``--write`` to regenerate it, or with a file of audit results to print the rule table.
"""

import sys
from pathlib import Path
from typing import Any, NamedTuple

import orjson
import pytest

from callguard.engine.auditor import audit_call
from callguard.policy.loader import load_policies, parse_yaml
from callguard.policy.registry import DETECTORS, ENGINE
from callguard.schema import AuditResult, CallRecord, Speaker, Verdict

ROOT = Path(__file__).resolve().parents[2]
CALLS = ROOT / "tests" / "fixtures" / "calls"
JSONL = ROOT / "tests" / "fixtures" / "all_calls.jsonl"
SPEAKERS = {"A: ": "agent", "C: ": "customer"}


class Case(NamedTuple):
    """A fixture call with what is expected of it."""

    name: str
    call: CallRecord
    verdict: str
    findings: set[tuple[str, int | None]]


def load_cases() -> list[Case]:
    """Read all fixture files; turns are written as ``A: text`` or ``C: text``."""
    cases = []
    for path in sorted(CALLS.glob("*.yaml")):
        for kind, entry in parse_yaml(path.read_text(encoding="utf-8")).items():
            record: dict[str, Any] = dict(entry["call"])
            record["turns"] = [
                {"idx": i, "speaker": SPEAKERS[line[:3]], "text": line[3:]}
                for i, line in enumerate(record["turns"])
            ]
            expected = entry["expect"]
            findings = {(rule_id, turn) for rule_id, turn in expected["findings"]}
            call = CallRecord.model_validate(record)
            cases.append(Case(f"{path.stem}-{kind}", call, expected["verdict"], findings))
    return cases


def fired(verdict: Verdict) -> set[tuple[str, int | None]]:
    """Return the rules that fired and the turns they fired at."""
    return {(finding.rule_id, finding.turn_idx) for finding in verdict.findings}


POLICIES = load_policies(ROOT / "policies")
CASES = load_cases()


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_fixture_call(case: Case) -> None:
    verdict = audit_call(case.call, POLICIES)

    assert fired(verdict) == case.findings
    assert verdict.verdict == case.verdict


def as_jsonl() -> bytes:
    """Return all calls as JSON lines, with the expected findings as labels."""
    lines = []
    for case in CASES:
        labels = [
            {
                "rule_id": rule_id,
                "turn_idx": 0 if turn is None else turn,
                "severity": POLICIES.rule(rule_id).severity.value,
            }
            for rule_id, turn in sorted(case.findings, key=str)
            # What the caller does is noted as INFO; only agent behaviour is labelled.
            if turn is None or case.call.turns[turn].speaker is Speaker.AGENT
        ]
        record = case.call.model_dump(mode="json", exclude_none=True, exclude={"warnings"})
        record |= {"labels": labels, "expected_verdict": case.verdict}
        lines.append(orjson.dumps(record, option=orjson.OPT_APPEND_NEWLINE))
    return b"".join(lines)


def test_jsonl_copy_is_up_to_date() -> None:
    """If this fails, run this file with ``--write``."""
    assert JSONL.read_bytes() == as_jsonl()


def rule_of(case_name: str) -> str:
    """Return the rule a file is about: ``rbi_harsh_008_consequence`` gives RBI-HARSH-008."""
    stem = case_name.rsplit("-", 1)[0]
    parts = stem.split("_")
    return "-".join(parts[: 2 if parts[0] == "sys" else 3]).upper()


def test_every_rule_has_both_kinds_of_call() -> None:
    rules = {rule.id for rule in POLICIES.rules_for(None, None)} - {"FACT-AMBIGUOUS"}

    for kind in ("positive", "hard_negative"):
        assert {rule_of(case.name) for case in CASES if case.name.endswith(f"-{kind}")} == rules


def test_every_shipped_rule_has_a_detector() -> None:
    rules = POLICIES.rules_for(None, None)
    used = {check.detector for rule in rules for check in rule.checks}

    assert used <= {*DETECTORS, ENGINE}


def print_table(results: Path) -> bool:
    """Print what an audit result file says about every rule; return whether all rows are right."""
    lines = results.read_bytes().splitlines()
    verdicts = {v.call_id: v for line in lines if (v := AuditResult(**orjson.loads(line)).verdict)}
    all_right = len(lines) == len(CASES)
    print(
        f"{'rule':14} {'fixture':27} {'positive':9} {'fired':32} {'hard neg.':10} {'fired':20} ok"
    )
    for stem in sorted(
        {case.name.rsplit("-", 1)[0] for case in CASES}, key=lambda s: (rule_of(f"{s}-"), s)
    ):
        columns, right = [], True
        for kind in ("positive", "hard_negative"):
            case = next(c for c in CASES if c.name == f"{stem}-{kind}")
            verdict = verdicts[case.call.call_id]
            right &= fired(verdict) == case.findings and verdict.verdict == case.verdict
            rules = {
                f"{f.rule_id}{' INFO' if f.severity == 'INFO' else ''}" for f in verdict.findings
            }
            columns += [verdict.verdict.value, ", ".join(sorted(rules)) or "-"]
        all_right &= right
        row = f"{columns[0]:9} {columns[1]:32} {columns[2]:10} {columns[3]:20}"
        print(f"{rule_of(f'{stem}-'):14} {stem:27} {row} {'yes' if right else 'NO'}")
    return all_right


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        JSONL.write_bytes(as_jsonl())
    else:
        sys.exit(0 if print_table(Path(sys.argv[1])) else 1)
