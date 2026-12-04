"""ASR quirks: joining spelled letters and digits, percent words.

Speech recognisers write spelled-out text one character at a time ("A B C D E 1 2 3 4 F", "nine
eight double five"). Runs of such characters are joined, so later stages see one word or number.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from callguard.normalize.number_words import ENGLISH_TENS, ENGLISH_UNITS, HINDI_NUMBERS
from callguard.normalize.spans import Edit, MappedText

_PERCENT_WORDS = re.compile(
    r"\b(?:per\s?cent(?:age)?|pratishat|pratishath|prtishat|fisadi|feesadi|takka|taka)\b"
)

_DIGIT_WORDS = (
    {word: str(value) for word, value in HINDI_NUMBERS.items() if value < 10}
    | {word: str(value) for word, value in ENGLISH_UNITS.items()}
    | {"oh": "0"}
)
_REPEATS = {"double": 2, "triple": 3}
_MULTIPLIERS = re.compile(r"\s*(?:hundred|sau|thousand|hazaa?r|hajaa?r|lakh|lac|crore|karod)\b")

# Letters and digits are glued together only when they form one of these Indian identifiers.
# Otherwise "E M I 1 2 4 9 9" would become one meaningless word.
_PAN = r"[a-z]{5}[0-9]{4}[a-z]"
_IFSC = r"[a-z]{4}0[a-z0-9]{6}"
_IDENTIFIER = re.compile(rf"{_PAN}|{_IFSC}")

_WORD = re.compile(r"[^\W_]+")
_MIN_SPELLED = 3


@dataclass(frozen=True, slots=True)
class _Element:
    """One spoken element: a letter, a digit, "double five" or "p for papa"."""

    start: int
    end: int
    chars: str
    spelled: bool = True
    repeated: bool = False


def join_spelled(mapped: MappedText) -> MappedText:
    """Join runs of spelled characters and write percent words as ``%``."""
    joined = mapped.rewrite(
        edit for run in _runs(mapped.text) for edit in _join_run(mapped.text, run)
    )
    return joined.rewrite(
        Edit(m.start(), m.end(), "%") for m in _PERCENT_WORDS.finditer(joined.text)
    )


def _runs(text: str) -> Iterator[list[_Element]]:
    """Yield maximal runs of elements separated only by spaces, dots or hyphens."""
    words = list(_WORD.finditer(text))
    run: list[_Element] = []
    i = 0
    while i < len(words):
        element, used = _element(text, words, i)
        if run and (element is None or text[run[-1].end : element.start].strip(" .-")):
            yield run
            run = []
        if element is not None:
            run.append(element)
        i += used
    if run:
        yield run


def _element(text: str, words: list[re.Match[str]], i: int) -> tuple[_Element | None, int]:
    """Read the element at word ``i``; return it with the number of words it uses."""
    word = words[i].group()
    following = words[i + 1].group() if i + 1 < len(words) else ""
    start = words[i].start()
    if word in _REPEATS and (char := _single(following)):
        end = words[i + 1].end()
        return _Element(start, end, char * _REPEATS[word], repeated=True), 2
    if char := _single(word):
        example = words[i + 2].group() if i + 2 < len(words) else ""
        if following == "for" and char.isalpha() and len(example) > 2 and example[0] == char:
            return _Element(start, words[i + 2].end(), char), 3
        return _Element(start, words[i].end(), char), 1
    if word.isascii() and word.isdigit() and len(word) <= 4:
        return _Element(start, words[i].end(), word, spelled=False), 1
    return None, 1


def _single(word: str) -> str:
    """Return the single character a word stands for, or an empty string."""
    if len(word) == 1 and word.isascii():
        return word
    return _DIGIT_WORDS.get(word, "")


def _join_run(text: str, run: list[_Element]) -> Iterator[Edit]:
    """Yield the edits that join one run: identifiers first, then letters and digits apart."""
    i = 0
    while i < len(run):
        start, end = i, _identifier_end(run, i)
        if end is None:
            end = i + 1
            while (
                end < len(run) and _same_class(run[i], run[end]) and not _identifier_end(run, end)
            ):
                end += 1
            i = end
            if run[start].chars[0].isdigit():
                # "ninety eight seven" is 98 then 7; "nine five hundred" is 9 then 500.
                start += _follows_tens(text, run[start])
                end -= bool(_MULTIPLIERS.match(text, run[end - 1].end))
            if not _is_joinable(run[start:end]):
                continue
        yield Edit(run[start].start, run[end - 1].end, "".join(e.chars for e in run[start:end]))
        i = end if end > i else i


def _identifier_end(run: list[_Element], i: int) -> int | None:
    """Return the index after a spelled PAN or IFSC that starts at element ``i``."""
    chars = ""
    for end in range(i, len(run)):
        chars += run[end].chars
        if len(chars) >= 10 and _IDENTIFIER.fullmatch(chars):
            return end + 1
        if len(chars) > 11:
            break
    return None


def _same_class(first: _Element, other: _Element) -> bool:
    """Return whether two elements are both spelled letters or both spelled digits."""
    return first.spelled and other.spelled and first.chars[0].isdigit() == other.chars[0].isdigit()


def _is_joinable(group: list[_Element]) -> bool:
    """Require three spelled characters, or digits containing "double" or "triple"."""
    if not group or not group[0].spelled:
        return False
    if len(group) >= _MIN_SPELLED:
        return True
    return group[0].chars[0].isdigit() and any(element.repeated for element in group)


def _follows_tens(text: str, element: _Element) -> bool:
    """Return whether the word just before a digit is a tens word such as "ninety"."""
    before = text[: element.start].rstrip(" -").rsplit(" ", 1)[-1]
    return before in ENGLISH_TENS and element.chars != "0" and not element.repeated
