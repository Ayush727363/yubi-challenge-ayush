"""I2: the same call, policy and model give the same verdict, byte for byte."""

import os
import subprocess
import sys
from pathlib import Path

import orjson
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.schema import CallRecord
from support.calls import calls, without_timings
from support.fixtures import CASES, POLICIES, ROOT

pytestmark = pytest.mark.invariants


@given(calls())
def test_same_process_gives_the_same_verdict(call: CallRecord) -> None:
    first, second = audit_call(call, POLICIES), audit_call(call, POLICIES)

    assert without_timings(first) == without_timings(second)


def _audit_in_new_process(source: Path, hash_seed: int) -> list[bytes]:
    """Run the real command in a fresh interpreter with its own string hashing."""
    target = source.with_name(f"out-{hash_seed}.jsonl")
    command = [sys.executable, "-m", "callguard.cli", "audit"]
    arguments = ["--input", str(source), "--out", str(target), "--policies", str(ROOT / "policies")]
    environment = os.environ | {"PYTHONHASHSEED": str(hash_seed)}
    done = subprocess.run(  # noqa: S603
        [*command, *arguments], env=environment, capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[-2000:]
    results = [orjson.loads(line) for line in target.read_bytes().splitlines()]
    for result in results:
        result["verdict"].pop("timings_ms")
    return [orjson.dumps(result) for result in results]


@settings(max_examples=2)
@given(st.tuples(*(calls(f"C-{i}") for i in range(40))))
def test_other_processes_give_the_same_bytes(
    tmp_path_factory: pytest.TempPathFactory, generated: tuple[CallRecord, ...]
) -> None:
    source = tmp_path_factory.mktemp("i2") / "calls.jsonl"
    everything = [*(case.call for case in CASES), *generated]
    source.write_text("\n".join(call.model_dump_json() for call in everything), encoding="utf-8")

    reference = _audit_in_new_process(source, 0)

    assert len(reference) == len(everything)
    assert _audit_in_new_process(source, 1) == reference
    assert _audit_in_new_process(source, 4242) == reference
