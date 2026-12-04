"""Matches policy phrases in text and decides whether words are negated.

Both work on the numeric view of an utterance. Negation is local: a negator counts only if it stands
close to the words it would negate, in the same statement.
"""

import re
from bisect import bisect_right
from functools import lru_cache

from pydantic import BaseModel

from callguard.normalize import normalize
from callguard.policy.params import Phrase

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
_STATEMENT_END = re.compile(r"[.,;:?!]|\b(?:but|lekin|magar|however|balki)\b")
_SENTENCE_END = re.compile(r"(?<!\brs)[.;?!](?=\s|$)|\b(?:but|lekin|magar|however|balki)\b")

_ENGLISH_NOT = r"(?:not|never|no|cannot|unable|without|\w+n't|dont|wont|cant|didnt|isnt)"
_HINDI_NOT = r"(?:nahin?|mat|bina)"
_NOT_BEFORE = re.compile(
    rf"\b{_ENGLISH_NOT}\b(?:\s+[\w']+){{0,2}}\s*$|\b{_HINDI_NOT}\s+(?:\w+\s+)?$"
)
_NOT_AFTER = re.compile(rf"\s*\b(?:{_HINDI_NOT}|not)\b")

Span = tuple[int, int]


def find_phrase(text: str, phrase: Phrase) -> Span | None:
    """Return the span of the first occurrence of a phrase that is meant as said, or None.

    One term of every group must occur, without overlapping another group's term, all within
    ``within_words`` words of each other. None of them may be negated, and no ``unless`` term may be
    said in the same sentence.
    """
    groups = []
    for terms in phrase.all_of:
        occurrences = _occurrences(text, terms)
        if not occurrences:
            return None
        groups.append(occurrences)
    words = [match.start() for match in _WORD.finditer(text)]
    for anchor in groups[0]:
        chosen = [anchor]
        for occurrences in groups[1:]:
            free = [span for span in occurrences if not any(_overlap(span, c) for c in chosen)]
            if not free:
                break
            chosen.append(min(free, key=lambda span: (abs(span[0] - anchor[0]), span)))
        if len(chosen) < len(groups):
            continue
        start, end = min(s for s, _ in chosen), max(e for _, e in chosen)
        length = bisect_right(words, end - 1) - bisect_right(words, start) + 1
        if length > phrase.within_words + 1 or _is_phrase_negated(text, chosen):
            continue
        if not (phrase.unless and _is_excused(text, start, end, phrase.unless)):
            return start, end
    return None


def find_terms(text: str, terms: tuple[str, ...]) -> list[Span]:
    """Return every occurrence of any of the terms, longest term first at each position."""
    return _occurrences(text, terms)


def prepare(policy_part: object) -> None:
    """Compile every list of terms in a policy model now, not when the first call needs it."""
    if isinstance(policy_part, BaseModel):
        for name in type(policy_part).model_fields:
            prepare(getattr(policy_part, name))
    elif isinstance(policy_part, dict):
        prepare(tuple(policy_part.values()))
    elif isinstance(policy_part, tuple) and policy_part:
        if all(type(item) is str for item in policy_part):
            _compile(policy_part)
        else:
            for item in policy_part:
                prepare(item)


def is_negated(text: str, start: int, end: int) -> bool:
    """Return whether the words at a span are negated by the words right next to them."""
    return bool(_NOT_BEFORE.search(statement_before(text, start)) or _NOT_AFTER.match(text, end))


def statement_before(text: str, position: int, limit: int = 120) -> str:
    """Return the text of the current statement up to a position."""
    segment = text[max(0, position - limit) : position]
    ends = [match.end() for match in _STATEMENT_END.finditer(segment)]
    return segment[ends[-1] :] if ends else segment


def statement_after(text: str, position: int, limit: int = 120) -> str:
    """Return the rest of the current statement from a position."""
    segment = text[position : position + limit]
    end = _STATEMENT_END.search(segment)
    return segment[: end.start()] if end else segment


def _is_phrase_negated(text: str, chosen: list[Span]) -> bool:
    """Return whether any chosen term is negated by a word that is not itself part of the phrase.

    In "EMI nahi bhari" with the terms "emi" and "nahi bhar*", the negator belongs to the phrase.
    """
    for start, end in chosen:
        after = _NOT_AFTER.match(text, end)
        if after and not any(s < after.end() and after.start() < e for s, e in chosen):
            return True
        statement = statement_before(text, start)
        before = _NOT_BEFORE.search(statement)
        if before:
            at = start - len(statement) + before.start()
            if not any(s <= at < e for s, e in chosen):
                return True
    return False


def sentence_around(text: str, start: int, end: int) -> Span:
    """Return the bounds of the sentence that contains a span. Commas do not end a sentence."""
    ends = [match.end() for match in _SENTENCE_END.finditer(text, 0, start)]
    following = _SENTENCE_END.search(text, end)
    return ends[-1] if ends else 0, following.start() if following else len(text)


def _is_excused(text: str, start: int, end: int, unless: tuple[str, ...]) -> bool:
    low, high = sentence_around(text, start, end)
    return any(
        low <= s and e <= high and not is_negated(text, s, e) for s, e in _occurrences(text, unless)
    )


def _overlap(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _occurrences(text: str, terms: tuple[str, ...]) -> list[Span]:
    return [match.span() for match in _compile(terms).finditer(text)]


@lru_cache(maxsize=1024)
def _compile(terms: tuple[str, ...]) -> re.Pattern[str]:
    """Compile plain terms into one pattern; longer terms win at the same position.

    Terms are normalized like the text they are matched against, where "set to zero" is "set to 0".
    """
    patterns = []
    for term in sorted(terms, key=lambda t: (-len(t), t)):
        written = normalize(term.removesuffix("*")).numeric.text
        words = r"\s+".join(re.escape(word) for word in written.split())
        patterns.append(words + (r"\w*" if term.endswith("*") else ""))
    return re.compile(rf"(?<!\w)(?:{'|'.join(patterns)})(?!\w)")
