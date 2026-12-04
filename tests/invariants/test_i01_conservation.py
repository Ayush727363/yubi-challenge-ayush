"""I1: every input record gets exactly one result, and every call id exactly one verdict.

Tested on the single-process file audit; P8 extends it to the multi-worker runner.
"""

import json
from typing import Any

import orjson
import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.engine.files import audit_file
from callguard.schema import AuditResult
from support.calls import records
from support.fixtures import POLICIES

pytestmark = pytest.mark.invariants


def _as_line(record: dict[str, Any]) -> bytes:
    return json.dumps(record).encode()


# Each line comes with the call id it should get a verdict for, or None if it must be rejected.
VALID = st.sampled_from(["C-0", "C-1", "C-2"]).flatmap(
    lambda call_id: records(call_id).map(lambda record: (_as_line(record), call_id))
)
INVALID = st.one_of(
    st.sampled_from(
        [
            b"{",
            b"[]",
            b"null",
            b'{"turns": []}',
            b'{"call_id": "C-0"}',
            b'{"call_id": 5, "turns": []}',
        ]
    ),
    records("C-0").map(lambda record: _as_line(record)[:-1]),
    records("C-0").map(lambda record: _as_line(record | {"turns": [{"speaker": "narrator"}]})),
    st.binary(min_size=1, max_size=30).map(lambda b: b"\xff" + b.replace(b"\n", b"")),
).map(lambda line: (line, None))
BLANK = st.sampled_from([b"", b"   ", b"\t"]).map(lambda line: (line, ""))


@given(
    lines=st.lists(st.one_of(VALID, VALID, INVALID, BLANK), max_size=8),
    newline=st.sampled_from([b"\n", b"\r\n"]),
    bom=st.booleans(),
    ends_with_newline=st.booleans(),
)
def test_every_line_gets_exactly_one_result(
    tmp_path_factory: pytest.TempPathFactory,
    lines: list[tuple[bytes, str | None]],
    newline: bytes,
    bom: bool,
    ends_with_newline: bool,
) -> None:
    source = tmp_path_factory.mktemp("i1") / "calls.jsonl"
    content = newline.join(line for line, _ in lines) + (newline if ends_with_newline else b"")
    source.write_bytes((b"\xef\xbb\xbf" if bom else b"") + content)
    expected: list[str | None] = []
    for _, call_id in lines:
        if call_id != "":  # blank lines are not records
            expected.append(None if call_id in expected else call_id)

    summary = audit_file(source, source.with_name("out.jsonl"), POLICIES)

    written = source.with_name("out.jsonl").read_bytes().splitlines()
    results = [AuditResult.model_validate(orjson.loads(line)) for line in written]
    assert [r.verdict.call_id if r.verdict else None for r in results] == expected
    assert summary.records == len(expected)
    assert summary.rejected == expected.count(None)
    assert sum(summary.verdicts.values()) + summary.rejected == summary.records
