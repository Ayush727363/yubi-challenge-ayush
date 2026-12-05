"""Hash chain: sha256 of the previous hash and the canonical JSON entry.

Each entry's hash covers its sequence number, time, call id, masked verdict and the previous hash.
Changing, deleting or reordering any entry therefore breaks every later link. Cutting off the end of
the chain leaves a valid shorter chain; that is caught only by comparing with an anchor kept
elsewhere (the hourly Merkle roots and the head hash printed in the report).
"""

from collections.abc import Sequence
from hashlib import sha256
from typing import Any

import orjson

GENESIS = "0" * 64


def canonical(entry: dict[str, Any]) -> bytes:
    """Return the bytes that are hashed: JSON with sorted keys and no spaces."""
    return orjson.dumps(entry, option=orjson.OPT_SORT_KEYS)


def link(previous: str, entry: dict[str, Any]) -> str:
    """Return the hash of an entry chained to the previous hash."""
    return sha256(bytes.fromhex(previous) + canonical(entry)).hexdigest()


def merkle_root(hashes: Sequence[str]) -> str:
    """Return the Merkle root of hex hashes; an odd node is paired with itself."""
    if not hashes:
        return GENESIS
    level = [bytes.fromhex(h) for h in hashes]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [sha256(a + b).digest() for a, b in zip(level[::2], level[1::2], strict=True)]
    return level[0].hex()
