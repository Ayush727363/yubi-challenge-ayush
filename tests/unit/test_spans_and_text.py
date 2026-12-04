"""OffsetMap and text cleaning: spans must always point at the right original characters."""

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.normalize.spans import Edit, MappedText
from callguard.normalize.text import clean


def test_replacement_maps_to_the_whole_source_phrase() -> None:
    mapped = MappedText.identity("rate saade chaudah hai").rewrite([Edit(5, 18, "14.5")])

    assert mapped.text == "rate 14.5 hai"
    assert mapped.to_original(5, 9) == (5, 18)
    assert mapped.to_original(6, 7) == (5, 18), "part of a replacement still returns all of it"
    assert mapped.to_original(0, 4) == (0, 4)
    assert mapped.to_original(10, 13) == (19, 22)


def test_rewrites_compose_back_to_the_first_text() -> None:
    first = MappedText.identity("aa bb cc dd").rewrite([Edit(0, 3, ""), Edit(3, 5, "B")])
    second = first.rewrite([Edit(0, 4, "xyz")])

    assert first.text == "B cc dd"
    assert second.text == "xyz dd"
    assert second.to_original(0, 3) == (3, 8)


@pytest.mark.parametrize(
    "edits",
    [[Edit(2, 2, "x")], [Edit(3, 5, ""), Edit(4, 6, "")], [Edit(0, 99, "")]],
    ids=["insertion", "overlap", "outside"],
)
def test_invalid_edits_are_rejected(edits: list[Edit]) -> None:
    with pytest.raises(ValueError, match="edits must be"):
        MappedText.identity("abcdefgh").rewrite(edits)


@pytest.mark.parametrize("span", [(0, 0), (2, 1), (0, 4), (-1, 2)])
def test_invalid_span_is_rejected(span: tuple[int, int]) -> None:
    with pytest.raises(ValueError, match="span"):
        MappedText.identity("abc").to_original(*span)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("  Aapka   RATE\tkya\n hai ", " aapka rate kya hai "),
        ("rate, umm, saade  chaudah", "rate, saade chaudah"),
        ("uh 1234 uhh 5678", "1234 5678"),
        ("haan haan boliye", "haan boliye"),
        ("haan", "haan"),
        ("summer hummus ahmed", "summer hummus ahmed"),
        ("14½%", "14.5%"),
        ("½ percent", "0.5 percent"),
        ("१४ प्रतिशत", "14 प्रतिशत"),
        ("12​34", "1234"),
        ("ＥＭＩ ５００", "emi 500"),
        ("don’t — stop", "don't - stop"),
        ("café", "café"),
    ],
)
def test_clean(text: str, expected: str) -> None:
    assert clean(text).text == expected


def test_clean_span_covers_combining_characters() -> None:
    original = "x café y"
    mapped = clean(original)
    start = mapped.text.index("caf")

    assert original[slice(*mapped.to_original(start, start + 4))] == "café"


# Text that mixes the scripts and oddities real transcripts contain.
MESSY = st.text(
    st.one_of(
        st.sampled_from("umhaern 0123456789.,-½₹́​‍\t\n😀ﬁİß"),
        st.characters(min_codepoint=0x900, max_codepoint=0x97F),
        st.characters(codec="utf-8"),
    ),
    max_size=60,
)


@given(MESSY)
def test_offsets_are_ordered_and_in_bounds(text: str) -> None:
    mapped = clean(text)
    starts, ends = mapped.offsets.starts, mapped.offsets.ends

    assert len(starts) == len(ends) == len(mapped.text)
    assert list(starts) == sorted(starts)
    assert list(ends) == sorted(ends)
    assert all(0 <= s < e <= len(text) for s, e in zip(starts, ends, strict=True))


@given(MESSY)
def test_each_character_comes_from_its_mapped_source(text: str) -> None:
    mapped = clean(text)
    for i, char in enumerate(mapped.text):
        source = text[slice(*mapped.to_original(i, i + 1))]
        if char.isalpha() and len(source) == 1:
            assert char in unicodedata.normalize("NFKC", source).casefold()


@given(MESSY)
def test_clean_leaves_nothing_to_normalize_in_digits_and_spaces(text: str) -> None:
    cleaned = clean(text).text

    assert "  " not in cleaned
    assert all(c in "0123456789" for c in cleaned if unicodedata.category(c) == "Nd")
