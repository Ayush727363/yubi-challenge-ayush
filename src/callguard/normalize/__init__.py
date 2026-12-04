"""Text normalization: numbers, dates and ASR quirks, with offsets back to the original."""

from dataclasses import dataclass

from callguard.normalize.asr import join_spelled
from callguard.normalize.numbers import NumberToken, rewrite_numbers
from callguard.normalize.spans import MappedText
from callguard.normalize.text import clean


@dataclass(frozen=True, slots=True)
class NormalizedText:
    """Two views of one utterance, both mapped back to the original.

    ``clean`` is lowercase text without fillers, for phrase matching. ``numeric`` also has spelled
    characters joined and numbers in digits; ``numbers`` holds its number tokens.
    """

    original: str
    clean: MappedText
    numeric: MappedText
    numbers: tuple[NumberToken, ...]


def normalize(text: str) -> NormalizedText:
    """Normalize one utterance. Pure: the result depends only on ``text``."""
    cleaned = clean(text)
    numeric, numbers = rewrite_numbers(join_spelled(cleaned))
    return NormalizedText(text, cleaned, numeric, numbers)
