"""OffsetMap: normalized index to original index, for evidence highlighting.

Every normalization stage returns a ``MappedText``: the new text plus, for each of its characters,
the half-open range of the *original* text that produced it. Stages compose, so a span found after
any number of rewrites maps back to the exact source characters.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple


class Edit(NamedTuple):
    """Replace ``text[start:end]`` with ``replacement``; an empty replacement deletes."""

    start: int
    end: int
    replacement: str


@dataclass(frozen=True, slots=True)
class OffsetMap:
    """Original ``[start, end)`` range of each normalized character.

    Invariant: ``starts`` and ``ends`` never decrease, so a span's first start and last end bound
    every source character it came from.
    """

    starts: tuple[int, ...]
    ends: tuple[int, ...]

    @classmethod
    def identity(cls, length: int) -> "OffsetMap":
        """Return the map of an unchanged text of the given length."""
        return cls(tuple(range(length)), tuple(range(1, length + 1)))

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map a non-empty normalized span to the original span it came from.

        The result can be wider than the normalized span (a replaced phrase is returned whole) but
        never cuts a source phrase in half.
        """
        if not 0 <= start < end <= len(self.starts):
            raise ValueError(f"span [{start}, {end}) is empty or outside the text")
        return self.starts[start], self.ends[end - 1]


@dataclass(frozen=True, slots=True)
class MappedText:
    """Text together with the map back to the original it was derived from."""

    text: str
    offsets: OffsetMap

    @classmethod
    def identity(cls, text: str) -> "MappedText":
        """Wrap an original text that has not been changed."""
        return cls(text, OffsetMap.identity(len(text)))

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map a non-empty span of ``text`` to a span of the original."""
        return self.offsets.to_original(start, end)

    def rewrite(self, edits: Iterable[Edit]) -> "MappedText":
        """Apply edits given in order and without overlap.

        Copied characters keep their mapping. Every character of a replacement maps to the whole
        source range it replaces. Deleted characters leave no trace in the output.
        """
        pieces: list[str] = []
        starts: list[int] = []
        ends: list[int] = []
        cursor = 0
        for edit in edits:
            if not cursor <= edit.start < edit.end <= len(self.text):
                raise ValueError("edits must be non-empty, ordered, disjoint and inside the text")
            pieces += (self.text[cursor : edit.start], edit.replacement)
            source_start, source_end = self.to_original(edit.start, edit.end)
            starts += self.offsets.starts[cursor : edit.start]
            starts += [source_start] * len(edit.replacement)
            ends += self.offsets.ends[cursor : edit.start]
            ends += [source_end] * len(edit.replacement)
            cursor = edit.end
        if cursor == 0:
            return self
        pieces.append(self.text[cursor:])
        starts += self.offsets.starts[cursor:]
        ends += self.offsets.ends[cursor:]
        return MappedText("".join(pieces), OffsetMap(tuple(starts), tuple(ends)))
