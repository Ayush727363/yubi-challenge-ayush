"""The hand-written fixture calls and the shipped policy."""

from pathlib import Path
from typing import Any, NamedTuple

from callguard.policy.loader import load_policies, parse_yaml
from callguard.schema import CallRecord, Severity, Verdict

ROOT = Path(__file__).resolve().parents[2]
CALLS = ROOT / "tests" / "fixtures" / "calls"
SPEAKERS = {"A: ": "agent", "C: ": "customer"}


class Case(NamedTuple):
    """A fixture call with what is expected of it."""

    name: str
    call: CallRecord
    verdict: str
    findings: set[tuple[str, int | None]]


def parse_turns(lines: list[str]) -> list[dict[str, Any]]:
    """Read turns written as ``A: text`` or ``C: text``."""
    return [
        {"idx": i, "speaker": SPEAKERS[line[:3]], "text": line[3:]} for i, line in enumerate(lines)
    ]


def load_cases() -> list[Case]:
    """Read all fixture files."""
    cases = []
    for path in sorted(CALLS.glob("*.yaml")):
        for kind, entry in parse_yaml(path.read_text(encoding="utf-8")).items():
            record = {**entry["call"], "turns": parse_turns(entry["call"]["turns"])}
            expected = entry["expect"]
            findings = {(rule_id, turn) for rule_id, turn in expected["findings"]}
            call = CallRecord.model_validate(record)
            cases.append(Case(f"{path.stem}-{kind}", call, expected["verdict"], findings))
    return cases


def fired(verdict: Verdict, *, info: bool = True) -> set[tuple[str, int | None]]:
    """Return the rules that fired and the turns they fired at."""
    return {
        (finding.rule_id, finding.turn_idx)
        for finding in verdict.findings
        if info or finding.severity is not Severity.INFO
    }


POLICIES = load_policies(ROOT / "policies")
CASES = load_cases()
