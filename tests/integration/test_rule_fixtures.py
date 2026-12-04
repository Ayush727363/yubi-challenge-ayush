"""Hand-written calls: each rule has a violation and a look-alike that must not fire.

Every call lists its exact findings, so an extra finding fails just like a missing one. Run this
file as a script to print the table of rules and verdicts.
"""

from pathlib import Path
from typing import Any, NamedTuple

import pytest

from callguard.engine.auditor import audit_call
from callguard.policy.loader import PolicySet, load_policies, parse_yaml
from callguard.policy.registry import DETECTORS, ENGINE
from callguard.schema import CallRecord, Verdict

ROOT = Path(__file__).resolve().parents[2]
CALLS = ROOT / "tests" / "fixtures" / "calls"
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


def implemented_only(policies: PolicySet) -> PolicySet:
    """Leave out checks whose detector arrives in P3b; without this every call is degraded."""
    packs = []
    for pack in policies.packs:
        rules = []
        for rule in pack.rules:
            checks = tuple(c for c in rule.checks if c.detector in {*DETECTORS, ENGINE})
            if checks:
                rules.append(rule.model_copy(update={"checks": checks}))
        packs.append(pack.model_copy(update={"rules": tuple(rules)}))
    return PolicySet(tuple(packs), policies.thresholds, policies.sha256)


def fired(verdict: Verdict) -> set[tuple[str, int | None]]:
    """Return the rules that fired and the turns they fired at."""
    return {(finding.rule_id, finding.turn_idx) for finding in verdict.findings}


POLICIES = implemented_only(load_policies(ROOT / "policies"))
CASES = load_cases()


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_fixture_call(case: Case) -> None:
    verdict = audit_call(case.call, POLICIES)

    assert fired(verdict) == case.findings
    assert verdict.verdict == case.verdict


def test_every_implemented_rule_has_both_kinds_of_call() -> None:
    rules = {rule.id for rule in POLICIES.rules_for(None, None)} - {"FACT-AMBIGUOUS"}
    files = {path.stem.upper().replace("_", "-").removesuffix("-001") for path in CALLS.iterdir()}

    assert {rule_id.removesuffix("-001") for rule_id in rules} == files
    assert len(CASES) == 2 * len(files)


@pytest.mark.xfail(strict=True, reason="behavioural detectors arrive in P3b")
def test_every_shipped_rule_has_a_detector() -> None:
    rules = load_policies(ROOT / "policies").rules_for(None, None)
    used = {check.detector for rule in rules for check in rule.checks}

    assert used <= {*DETECTORS, ENGINE}


def main() -> None:
    """Print rule, verdict and fired rules of both calls."""
    results = {case.name: (case, audit_call(case.call, POLICIES)) for case in CASES}
    print(f"{'rule':15} {'positive':7} {'fired':33} {'hard negative':14} fired")
    for stem in sorted({name.rsplit("-", 1)[0] for name in results}):
        columns = []
        for kind in ("positive", "hard_negative"):
            case, verdict = results[f"{stem}-{kind}"]
            ok = fired(verdict) == case.findings and verdict.verdict == case.verdict
            rules = ", ".join(sorted({f.rule_id for f in verdict.findings})) or "-"
            columns += [verdict.verdict.value, rules + ("" if ok else "  <-- UNEXPECTED")]
        rule_id = stem.upper().replace("_", "-")
        print(f"{rule_id:15} {columns[0]:8} {columns[1]:33} {columns[2]:13} {columns[3]}")


if __name__ == "__main__":
    main()
