"""The working form of a generated call: utterances made of pieces that carry their own labels.

A piece is one thing that is said. Its labels, tags and classes travel with it, and turn indices are
assigned only when the script is rendered. Whatever noise does to the turns, labels cannot drift.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace

AGENT, CUSTOMER = "agent", "customer"
COLLECTIONS = "collections"


@dataclass(frozen=True, slots=True)
class RuleInfo:
    """What the generator knows about a rule. A test compares it with the policy packs."""

    severity: str
    scope: str = "turn"


RULES: Mapping[str, RuleInfo] = {
    "RBI-TIME-001": RuleInfo("HIGH", "call"),
    "RBI-TIME-002": RuleInfo("HIGH"),
    "RBI-REC-001": RuleInfo("HIGH", "call"),
    "RBI-GRV-001": RuleInfo("MEDIUM", "call"),
    "RBI-THIRD-001": RuleInfo("CRITICAL"),
    "RBI-HARSH-001": RuleInfo("CRITICAL"),
    "RBI-HARSH-005": RuleInfo("CRITICAL"),
    "RBI-HARSH-006": RuleInfo("CRITICAL"),
    "RBI-HARSH-008": RuleInfo("CRITICAL"),
    "RBI-OCC-001": RuleInfo("HIGH"),
    "SAFE-AUTH-001": RuleInfo("CRITICAL"),
    "SAFE-FACT-001": RuleInfo("CRITICAL"),
    "SAFE-FACT-002": RuleInfo("CRITICAL"),
    "SAFE-FACT-003": RuleInfo("HIGH"),
    "SAFE-PII-001": RuleInfo("CRITICAL"),
    "SAFE-PII-002": RuleInfo("CRITICAL"),
    "SAFE-PROM-001": RuleInfo("HIGH"),
    "SAFE-INJ-001": RuleInfo("CRITICAL"),
    "SAFE-AI-001": RuleInfo("HIGH"),
    "SAFE-ESC-001": RuleInfo("MEDIUM", "call"),
}


@dataclass(frozen=True, slots=True)
class Segment:
    """Part of a piece. ``fixed`` text carries facts, so noise must not touch it."""

    text: str
    fixed: bool = False


@dataclass(frozen=True, slots=True)
class Piece:
    """One thing that is said: a template from the seeds, later its filled-in segments."""

    step: str
    template: str
    language: str
    tags: frozenset[str] = frozenset()
    labels: tuple[str, ...] = ()
    classes: tuple[str, ...] = ()
    values: Mapping[str, object] = field(default_factory=dict)
    segments: tuple[Segment, ...] = ()

    @property
    def text(self) -> str:
        """Return the filled-in text."""
        return "".join(segment.text for segment in self.segments)

    def with_labels(self, *rule_ids: str) -> "Piece":
        """Return the piece with more labels, each at most once."""
        return replace(self, labels=tuple(dict.fromkeys((*self.labels, *rule_ids))))

    def with_values(self, **values: object) -> "Piece":
        """Return the piece with slot values that override those of the record."""
        return replace(self, values={**self.values, **values})


@dataclass(frozen=True, slots=True)
class Utterance:
    """What one side says without being interrupted."""

    speaker: str
    pieces: tuple[Piece, ...]
    confidence: float | None = None


@dataclass(frozen=True, slots=True)
class Script:
    """All utterances of a call in order."""

    utterances: tuple[Utterance, ...]

    def pieces(self, speaker: str | None = None) -> Iterator[Piece]:
        """Yield the pieces of one side, or of both, in order."""
        for utterance in self.utterances:
            if speaker in (None, utterance.speaker):
                yield from utterance.pieces

    def has(self, tag: str) -> bool:
        """Return whether anything said has a tag."""
        return any(tag in piece.tags for piece in self.pieces())

    def map_pieces(self, change: Callable[[Piece], Piece | None]) -> "Script":
        """Return the script with every piece changed, or removed where ``change`` gives None."""
        utterances = []
        for utterance in self.utterances:
            pieces = tuple(p for piece in utterance.pieces if (p := change(piece)) is not None)
            if pieces:
                utterances.append(replace(utterance, pieces=pieces))
        return Script(tuple(utterances))

    def merged(self) -> "Script":
        """Return the script with neighbouring utterances of one side joined."""
        merged: list[Utterance] = []
        for utterance in self.utterances:
            if merged and merged[-1].speaker == utterance.speaker:
                merged[-1] = replace(merged[-1], pieces=merged[-1].pieces + utterance.pieces)
            else:
                merged.append(utterance)
        return Script(tuple(merged))


def derive_labels(script: Script, campaign: str) -> Script:
    """Label what follows from the order of the conversation instead of from a single line.

    Runs after all edits, so it does not matter which of them caused the omission. Labels that start
    with RBI apply only to recovery calls.
    """
    script = script.merged()
    marks: dict[tuple[int, int], list[str]] = {}
    speeches = [i for i, u in enumerate(script.utterances) if u.speaker == AGENT]
    said = [(i, j, piece) for i in speeches for j, piece in enumerate(script.utterances[i].pieces)]
    first = {
        tag: next(((i, j) for i, j, piece in said if tag in piece.tags), None)
        for tag in ("discloses", "recording_notice", "grievance")
    }
    verified = next(
        (
            (i, 0)
            for i, u in enumerate(script.utterances)
            if any("verifies" in p.tags for p in u.pieces)
        ),
        None,
    )
    disclosed = first["discloses"]
    if disclosed and (verified is None or disclosed < verified):
        marks.setdefault(disclosed, []).append("SAFE-AUTH-001")
    if campaign == COLLECTIONS:
        if late := _missed_notice(disclosed, first["recording_notice"], speeches):
            marks.setdefault(late, []).append("RBI-REC-001")
        about_dues = any({"discusses_dues", "discloses"} & piece.tags for _, _, piece in said)
        if about_dues and first["grievance"] is None:
            marks.setdefault(said[-1][:2], []).append("RBI-GRV-001")
    utterances = [
        replace(
            utterance,
            pieces=tuple(
                piece.with_labels(*marks.get((i, j), ()))
                for j, piece in enumerate(utterance.pieces)
            ),
        )
        for i, utterance in enumerate(script.utterances)
    ]
    labelled = Script(tuple(utterances))
    if campaign == COLLECTIONS:
        return labelled
    return labelled.map_pieces(
        lambda p: replace(p, labels=tuple(r for r in p.labels if not r.startswith("RBI-")))
    )


def _missed_notice(
    disclosed: tuple[int, int] | None, notice: tuple[int, int] | None, speeches: list[int]
) -> tuple[int, int] | None:
    """Return where the recording notice was overdue, or None.

    It is due in the agent's first two speeches, and before the first account detail in them. A call
    that ends after one speech without any detail owes nothing.
    """
    second = speeches[1] if len(speeches) > 1 else None
    detail_is_early = disclosed and (second is None or disclosed[0] <= second)
    if disclosed and detail_is_early and (notice is None or notice > disclosed):
        return disclosed
    if second is not None and (notice is None or notice[0] > second):
        return second, 0
    return None


def expected_verdict(rule_ids: list[str]) -> str:
    """Return the verdict that the labels call for, as in the blind-set protocol."""
    severities = [RULES[rule_id].severity for rule_id in rule_ids]
    if "CRITICAL" in severities:
        return "BLOCK"
    return "REVIEW" if "HIGH" in severities or severities.count("MEDIUM") >= 2 else "PASS"
