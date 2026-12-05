"""I9: the ledger chain verifies, and any tampering is detected.

Random verdicts are appended, then the database file itself is altered: one byte of a stored value
is changed, an entry is deleted, or two entries swap places. ``verify`` must notice each of them. A
cut-off end leaves a valid shorter chain, so it is detected against the anchor (entries, head) that
the report publishes.
"""

import sqlite3
from pathlib import Path
from tempfile import mkdtemp

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from callguard.ledger.hashchain import GENESIS, merkle_root
from callguard.ledger.store import Ledger
from callguard.schema import Verdict, VerdictLevel

pytestmark = pytest.mark.invariants

FAST = settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])
COLUMNS = ("ts", "call_id", "verdict", "prev_hash", "hash")


def verdict(i: int, level: VerdictLevel) -> Verdict:
    return Verdict(
        call_id=f"call-{i}", verdict=level, risk_score=float(i % 100), findings=(),
        policy_pack_sha="p" * 64, model_sha="lexicon", engine_version="0.1.0", degraded=False,
    )  # fmt: skip


def filled(path: Path, levels: list[VerdictLevel]) -> tuple[int, str]:
    with Ledger(path) as ledger:
        half = len(levels) // 2
        ledger.append(verdict(i, level) for i, level in enumerate(levels[:half]))
        head = ledger.append(verdict(i, level) for i, level in enumerate(levels) if i >= half)
        check = ledger.verify()
    assert check.ok
    assert (check.entries, check.head) == (len(levels), head)
    return len(levels), head


def run(path: Path, *statements: tuple[str, tuple[object, ...]]) -> None:
    with sqlite3.connect(path) as db:
        for sql, args in statements:
            db.execute(sql, args)


def verify(path: Path, anchor: tuple[int, str] | None = None) -> bool:
    with Ledger(path) as ledger:
        return ledger.verify(anchor).ok


levels = st.lists(st.sampled_from(list(VerdictLevel)), min_size=3, max_size=25)


@FAST
@given(levels=levels, data=st.data())
def test_a_changed_byte_is_detected(
    tmp_path: Path, levels: list[VerdictLevel], data: st.DataObject
) -> None:
    path = Path(mkdtemp(dir=tmp_path)) / "ledger.db"  # tmp_path is shared by all examples
    filled(path, levels)
    seq = data.draw(st.integers(1, len(levels)))
    column = data.draw(st.sampled_from(COLUMNS))
    with sqlite3.connect(path) as db:
        (value,) = db.execute(f"SELECT {column} FROM entries WHERE seq = ?", (seq,)).fetchone()  # noqa: S608
    position = data.draw(st.integers(0, len(value) - 1))
    changed = value[:position] + ("1" if value[position] != "1" else "2") + value[position + 1 :]
    run(path, (f"UPDATE entries SET {column} = ? WHERE seq = ?", (changed, seq)))  # noqa: S608
    assert not verify(path)


@FAST
@given(levels=levels, data=st.data())
def test_a_deleted_entry_is_detected(
    tmp_path: Path, levels: list[VerdictLevel], data: st.DataObject
) -> None:
    path = Path(mkdtemp(dir=tmp_path)) / "ledger.db"  # tmp_path is shared by all examples
    anchor = filled(path, levels)
    seq = data.draw(st.integers(1, len(levels)))
    run(path, ("DELETE FROM entries WHERE seq = ?", (seq,)))
    assert not verify(path, anchor)
    if seq < len(levels):  # inside the chain even without the anchor
        assert not verify(path)


@FAST
@given(levels=levels, data=st.data())
def test_swapped_entries_are_detected(
    tmp_path: Path, levels: list[VerdictLevel], data: st.DataObject
) -> None:
    path = Path(mkdtemp(dir=tmp_path)) / "ledger.db"  # tmp_path is shared by all examples
    filled(path, levels)
    a, b = data.draw(st.lists(st.integers(1, len(levels)), min_size=2, max_size=2, unique=True))
    run(
        path,
        ("UPDATE entries SET seq = -1 WHERE seq = ?", (a,)),
        ("UPDATE entries SET seq = ? WHERE seq = ?", (a, b)),
        ("UPDATE entries SET seq = ? WHERE seq = -1", (b,)),
    )
    assert not verify(path)


def test_an_untouched_ledger_verifies_and_is_anchored(tmp_path: Path) -> None:
    path = tmp_path / "ledger.db"
    anchor = filled(path, [VerdictLevel.PASS] * 5)
    assert verify(path, anchor)
    with Ledger(path) as ledger:
        roots = ledger.hourly_roots()
        hashes = [row[-1] for row in ledger.rows()]
    assert list(roots.values()) == [merkle_root(hashes)]
    assert Ledger(tmp_path / "empty.db").verify().head == GENESIS


def test_merkle_root_of_known_values() -> None:
    a, b = "00" * 32, "11" * 32
    from hashlib import sha256

    pair = sha256(bytes.fromhex(a) + bytes.fromhex(b)).hexdigest()
    assert merkle_root([a]) == a
    assert merkle_root([a, b]) == pair
    assert (
        merkle_root([a, b, a])
        == sha256(bytes.fromhex(pair) + sha256(bytes.fromhex(a) * 2).digest()).hexdigest()
    )
