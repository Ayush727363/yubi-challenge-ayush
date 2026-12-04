"""Unicode NFKC, whitespace, case folding and filler removal."""

import re
import unicodedata

from callguard.normalize.spans import Edit, MappedText, OffsetMap

# NFKC would turn "14½" into "141⁄2", so fractions become decimals first.
_FRACTIONS = {"½": ".5", "¼": ".25", "¾": ".75"}
_PUNCTUATION = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})

# A filler and the comma ASR often puts after it. A single "haan" is an answer, so only its
# repetitions are dropped.
_FILLER = re.compile(
    r"\b(?:u+m+|u+h+m*|h+m{2,}|e+r+m*|a+h+)\b,?\s*|\bhaan\b,?\s+(?=haan\b)",
)


def clean(text: str) -> MappedText:
    """Return lowercase, NFKC-normalized text with single spaces and no fillers."""
    return _drop_fillers(_fold_ascii(text) if text.isascii() else _fold_unicode(text))


def _fold_ascii(text: str) -> MappedText:
    """Lowercase ASCII and collapse whitespace; everything else maps one to one."""
    edits = [
        Edit(m.start(), m.end(), " ")
        for m in re.finditer(r"[\s\x00-\x1f\x7f]+", text)
        if m.group() != " "
    ]
    return MappedText(text.lower(), OffsetMap.identity(len(text))).rewrite(edits)


def _fold_unicode(text: str) -> MappedText:
    """Normalize cluster by cluster so that every output character has a known source."""
    pieces: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for start, end in _clusters(text):
        source = text[start:end]
        if source in _FRACTIONS:
            after_digit = bool(pieces) and pieces[-1].isdigit()
            folded = _FRACTIONS[source] if after_digit else "0" + _FRACTIONS[source]
        else:
            folded = _fold_cluster(source)
        for char in folded:
            if char == " " and pieces and pieces[-1] == " ":
                ends[-1] = end  # extend the previous space over this one
                continue
            pieces.append(char)
            starts.append(start)
            ends.append(end)
    return MappedText("".join(pieces), OffsetMap(tuple(starts), tuple(ends)))


def _clusters(text: str) -> list[tuple[int, int]]:
    """Split text into the smallest pieces that NFKC can normalize independently."""
    if unicodedata.is_normalized("NFKC", text):
        return [(i, i + 1) for i in range(len(text))]
    clusters: list[tuple[int, int]] = []
    start = 0
    for i in range(1, len(text) + 1):
        if i < len(text) and _joins_previous(text[start:i], text[i]):
            continue
        clusters.append((start, i))
        start = i
    return clusters


def _joins_previous(cluster: str, char: str) -> bool:
    """Return whether NFKC can merge or reorder ``char`` with the cluster before it."""
    if unicodedata.combining(char):
        return True
    separate = unicodedata.normalize("NFKC", cluster) + unicodedata.normalize("NFKC", char)
    return unicodedata.normalize("NFKC", cluster + char) != separate


def _fold_cluster(source: str) -> str:
    """Normalize one cluster: NFKC, case, ASCII digits, plain quotes, no invisible characters."""
    folded = unicodedata.normalize("NFKC", source).casefold().translate(_PUNCTUATION)
    out = []
    for char in folded:
        category = unicodedata.category(char)
        if category == "Nd":
            out.append(str(unicodedata.digit(char)))
        elif char.isspace() or category == "Cc":
            out.append(" ")
        elif category != "Cf":  # zero-width characters, joiners and direction marks
            out.append(char)
    return "".join(out)


def _drop_fillers(mapped: MappedText) -> MappedText:
    """Delete hesitation sounds so they cannot split a number or a phrase."""
    return mapped.rewrite(Edit(m.start(), m.end(), "") for m in _FILLER.finditer(mapped.text))
