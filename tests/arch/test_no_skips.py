"""No test may be switched off, except the placeholders that are scheduled for a later phase."""

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
SWITCHED_OFF = re.compile(r"pytest\.(?:mark\.)?(?:skip|skipif|xfail|importorskip)\b")
SCHEDULED = {"invariants/test_i09_ledger.py": "P8", "invariants/test_i13_scorer_parity.py": "P7"}


def test_only_scheduled_placeholders_are_skipped() -> None:
    found = {}
    for path in sorted(TESTS.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if path != Path(__file__).resolve() and SWITCHED_OFF.search(source):
            found[path.relative_to(TESTS).as_posix()] = re.findall(r"implemented in (P\d+)", source)

    assert found == {name: [phase] for name, phase in SCHEDULED.items()}
