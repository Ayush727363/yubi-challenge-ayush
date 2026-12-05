"""Append-only SQLite (WAL) store with chain verification and hourly anchors.

Only masked verdicts are stored (they are masked when built, invariant I8). The store is opened by
one writer; appends happen in a transaction that reads the current head, so the chain cannot fork.
"""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from callguard.ledger.hashchain import GENESIS, link, merkle_root
from callguard.schema import Verdict

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    seq INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    call_id TEXT NOT NULL,
    verdict TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
)
"""


@dataclass(frozen=True, slots=True)
class Check:
    """Result of verifying a ledger."""

    ok: bool
    entries: int
    head: str
    problem: str | None = None
    at_seq: int | None = None


class Ledger:
    """A hash-chained, append-only log of verdicts."""

    def __init__(self, path: Path) -> None:
        """Open or create the ledger file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute(_SCHEMA)

    def close(self) -> None:
        """Close the database."""
        self._db.close()

    def __enter__(self) -> "Ledger":
        """Use as a context manager."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close on leaving the block."""
        self.close()

    def append(self, verdicts: Iterable[Verdict], now: datetime | None = None) -> str:
        """Append verdicts in one transaction and return the new head hash."""
        ts = (now or datetime.now(UTC)).isoformat()
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                "SELECT seq, hash FROM entries ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq, head = row if row else (0, GENESIS)
            for verdict in verdicts:
                seq += 1
                entry = _entry(seq, ts, verdict.call_id, verdict.model_dump_json())
                previous, head = head, link(head, {**entry, "prev_hash": head})
                self._db.execute(
                    "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?)",
                    (seq, ts, verdict.call_id, entry["verdict"], previous, head),
                )
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        return head

    def rows(self) -> Iterator[tuple[int, str, str, str, str, str]]:
        """Yield the stored rows in sequence order."""
        with closing(self._db.execute("SELECT * FROM entries ORDER BY seq")) as cursor:
            yield from cursor

    def verify(self, anchor: tuple[int, str] | None = None) -> Check:
        """Recompute the chain. With an anchor (entries, head) a cut-off tail is detected too."""
        expected_seq, previous = 1, GENESIS
        count = 0
        for seq, ts, call_id, verdict, prev_hash, stored in self.rows():
            if seq != expected_seq:
                return Check(False, count, previous, "a sequence number is missing", seq)
            if prev_hash != previous:
                return Check(
                    False, count, previous, "the link to the previous entry is broken", seq
                )
            entry = {**_entry(seq, ts, call_id, verdict), "prev_hash": prev_hash}
            if link(previous, entry) != stored:
                return Check(False, count, previous, "an entry was changed", seq)
            previous, expected_seq, count = stored, expected_seq + 1, count + 1
        if anchor is not None and anchor != (count, previous):
            return Check(False, count, previous, "the ledger does not end at the anchor")
        return Check(True, count, previous)

    def hourly_roots(self) -> dict[str, str]:
        """Return the Merkle root of each hour's entry hashes, the anchors to publish elsewhere."""
        hours: dict[str, list[str]] = {}
        for _, ts, _, _, _, stored in self.rows():
            hours.setdefault(ts[:13], []).append(stored)
        return {hour: merkle_root(hashes) for hour, hashes in sorted(hours.items())}


def _entry(seq: int, ts: str, call_id: str, verdict: str) -> dict[str, Any]:
    return {"seq": seq, "ts": ts, "call_id": call_id, "verdict": verdict}
