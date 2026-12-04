"""PII detection and masking. All identifiers are synthetic and built from checksums."""

from collections.abc import Callable

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from callguard.extract.pii import (
    PiiKind,
    find_pii,
    luhn_valid,
    named_kinds,
    pan_valid,
    verhoeff_valid,
)
from callguard.normalize import normalize
from callguard.redact import mask


def with_check_digit(payload: str, validator: Callable[[str], bool]) -> str:
    """Append the check digit that makes the payload valid."""
    return next(payload + c for c in "0123456789" if validator(payload + c))


AADHAAR = with_check_digit("23412341234", verhoeff_valid)
BAD_AADHAAR = AADHAAR[:-1] + str((int(AADHAAR[-1]) + 1) % 10)
CARD = with_check_digit("411111111111111", luhn_valid)
BAD_CARD = CARD[:-1] + str((int(CARD[-1]) + 1) % 10)
WORDS = "zero one two three four five six seven eight nine".split()


def groups(digits: str, separator: str = " ") -> str:
    """Write digits in groups of four."""
    return separator.join(digits[i : i + 4] for i in range(0, len(digits), 4))


def spoken(digits: str) -> str:
    """Write digits as English words."""
    return " ".join(WORDS[int(d)] for d in digits)


def kinds(text: str) -> list[tuple[str, bool]]:
    """Return (kind, valid) of each mention."""
    return [(m.kind.value, m.valid) for m in find_pii(normalize(text))]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"aadhaar {AADHAAR}", [("aadhaar", True)]),
        (f"number hai {groups(AADHAAR)} ji", [("aadhaar", True)]),
        (groups(AADHAAR, "-"), [("aadhaar", True)]),
        (groups(AADHAAR, ", "), [("aadhaar", True)]),
        (spoken(AADHAAR), [("aadhaar", True)]),
        (" ".join(AADHAAR), [("aadhaar", True)]),
        (f"{AADHAAR[:4]} umm {AADHAAR[4:8]} uh {AADHAAR[8:]}", [("aadhaar", True)]),
        (f"your aadhar is {BAD_AADHAAR}", [("aadhaar", False)]),
        (f"card {groups(CARD)}", [("card", True)]),
        (f"card number {BAD_CARD}", [("card", False)]),
        (f"your reference number is {groups(AADHAAR)}", []),
        (f"reference number, aadhaar {groups(AADHAAR)}", [("aadhaar", True)]),
        ("ABCPE1234F", [("pan", True)]),
        ("A B C P E 1 2 3 4 F", [("pan", True)]),
        ("ABCDE1234F", [("pan", False)]),
        ("pan abcpe 1234 f", [("pan", True)]),
        ("pan abcp e123 4f", [("pan", True)]),
        ("abcp e123 4f", []),
        ("account number 123456789012", [("account", True)]),
        ("khata 1234 5678 901", [("account", True)]),
        ("account number 9876543210", [("account", True)]),
        ("call me on 9876543210", [("phone", True)]),
        ("+91 98765 43210", [("phone", True)]),
        ("ninety eight seventy six fifty four thirty two ten", [("phone", True)]),
        (f"pan ABCPE1234F aadhaar {AADHAAR}", [("pan", True), ("aadhaar", True)]),
        # Not PII
        ("XXXX XXXX 4821", []),
        ("card ending 4821", []),
        ("last four digits four eight two one", []),
        ("total 5000 a month", []),
        ("outstanding 2,45,000 rupees", []),
        ("two lakh forty five thousand", []),
        ("rs 12499 and rs 245000", []),
        ("loan 123456789012", []),
        (BAD_AADHAAR, []),
        ("", []),
    ],
)
def test_find_pii(text: str, expected: list[tuple[str, bool]]) -> None:
    assert kinds(text) == expected


@pytest.mark.parametrize(
    ("pan", "expected"),
    [
        ("ABCPE1234F", True),
        ("abcce1234f", True),
        ("ABCDE1234F", False),  # D is not a holder type
        ("ABCP1234F", False),
        ("ABCPE12345", False),
        (" ABCPE1234F", False),
    ],
)
def test_pan_rule(pan: str, expected: bool) -> None:
    assert pan_valid(pan) is expected


def test_mention_span_is_the_source_text() -> None:
    text = f"Sir, aapka number {groups(AADHAAR)} hai"
    (mention,) = find_pii(normalize(text))

    assert mention.kind is PiiKind.AADHAAR
    assert text[mention.start : mention.end] == groups(AADHAAR)


def test_mention_knows_whether_its_type_is_named() -> None:
    def cued(text: str) -> list[bool]:
        return [m.cued for m in find_pii(normalize(text))]

    assert cued("your pan is ABCDE1234F") == [True]
    assert cued("ABCDE1234F") == [False]
    assert cued(f"aadhaar {BAD_AADHAAR}") == [True]
    assert named_kinds(normalize("aadhaar ya pan card")) == {
        PiiKind.AADHAAR,
        PiiKind.PAN,
        PiiKind.CARD,
    }


def test_mention_does_not_carry_the_value() -> None:
    assert AADHAAR not in repr(find_pii(normalize(AADHAAR)))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("PAN ABCPE1234F hai", "PAN XXXXXXXXXX hai"),
        ("PAN ABCDE1234F hai", "PAN XXXXXXXXXX hai"),
        ("A B C P E 1 2 3 4 F", "X X X X X X X X X X"),
        ("call 98765-43210 now", "call XXXXX-XXXXX now"),
        (f"no {groups(BAD_AADHAAR)}.", "no XXXX XXXX XXXX."),
        ("loan 123456789012", "loan XXXXXXXXXXXX"),
        ("double nine double eight double seven 6 5 4 3", None),
        ("EMI Rs 12,499, rate 14%, due 10/12/2026", "EMI Rs 12,499, rate 14%, due 10/12/2026"),
        ("ABCP E123 4F", "XXXX XXXX XX"),
        ("card ending 4821", "card ending 4821"),
        ("", ""),
    ],
)
def test_mask(text: str, expected: str | None) -> None:
    masked = mask(text)

    if expected is None:
        assert not set(masked) - set("X ")
    else:
        assert masked == expected


PIECES = st.lists(
    st.one_of(
        st.sampled_from(
            [
                AADHAAR,
                groups(AADHAAR),
                CARD,
                "ABCPE1234F",
                "ABCDE1234F",
                "98765 43210",
                spoken(AADHAAR),
                "pan",
                "account",
                "aadhaar",
                "umm",
                "rs",
                "a",
                "x",
                "double",
            ]
        ),
        st.text(alphabet="0123456789 ,.-", max_size=14),
        st.text(max_size=5),
    ),
    max_size=8,
).flatmap(lambda parts: st.sampled_from([" ", ", ", "-", ""]).map(lambda sep: sep.join(parts)))


@given(PIECES)
@example(f"{AADHAAR}-000000000.0")  # once left the second number visible
@example(f"{AADHAAR}-12,45,00,000")
def test_mask_keeps_length_is_idempotent_and_leaves_no_pii(text: str) -> None:
    masked = mask(text)

    assert len(masked) == len(text)
    assert mask(masked) == masked
    assert find_pii(normalize(masked)) == []


@given(PIECES)
def test_mask_changes_only_letters_and_digits_to_x(text: str) -> None:
    for before, after in zip(text, mask(text), strict=True):
        assert after == before or (before.isalnum() and after == "X")
