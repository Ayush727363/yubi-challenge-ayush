"""I14: the checksum validators agree with independently written reference implementations."""

from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.extract.pii import luhn_valid, verhoeff_valid

pytestmark = pytest.mark.invariants

Validator = Callable[[str], bool]
DIGITS = st.text(alphabet="0123456789", min_size=1, max_size=24)


def dihedral_product(a: int, b: int) -> int:
    """Multiply in D5 by definition: 0-4 are rotations, 5-9 reflections. No lookup table."""
    if a < 5:
        return (a + b) % 5 if b < 5 else 5 + (a + b) % 5
    return 5 + (a - b) % 5 if b < 5 else (a - b) % 5


def reference_verhoeff(digits: str) -> bool:
    """Verhoeff from group arithmetic, applying the base permutation one step at a time."""
    base = [1, 5, 7, 6, 2, 8, 3, 0, 9, 4]
    check = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        for _ in range(position % 8):
            value = base[value]
        check = dihedral_product(check, value)
    return check == 0


def reference_luhn(digits: str) -> bool:
    """Luhn by adding the decimal digits of each doubled number."""
    doubled = [c if i % 2 == 0 else str(2 * int(c)) for i, c in enumerate(digits[::-1])]
    return sum(int(c) for c in "".join(doubled)) % 10 == 0


@given(DIGITS)
def test_verhoeff_matches_reference(digits: str) -> None:
    assert verhoeff_valid(digits) == reference_verhoeff(digits)


@given(DIGITS)
def test_luhn_matches_reference(digits: str) -> None:
    assert luhn_valid(digits) == reference_luhn(digits)


@pytest.mark.parametrize("validator", [verhoeff_valid, luhn_valid])
@given(payload=DIGITS)
def test_each_payload_has_exactly_one_check_digit(validator: Validator, payload: str) -> None:
    assert sum(validator(payload + check) for check in "0123456789") == 1


@pytest.mark.parametrize("validator", [verhoeff_valid, luhn_valid])
@given(payload=DIGITS, data=st.data())
def test_every_single_digit_error_is_detected(
    validator: Validator, payload: str, data: st.DataObject
) -> None:
    number = next(payload + c for c in "0123456789" if validator(payload + c))
    i = data.draw(st.integers(0, len(number) - 1))
    wrong = data.draw(st.sampled_from([d for d in "0123456789" if d != number[i]]))

    assert not validator(number[:i] + wrong + number[i + 1 :])


@given(payload=DIGITS, data=st.data())
def test_verhoeff_detects_every_adjacent_swap(payload: str, data: st.DataObject) -> None:
    number = next(payload + c for c in "0123456789" if verhoeff_valid(payload + c))
    i = data.draw(st.integers(0, len(number) - 2))
    if number[i] != number[i + 1]:
        swapped = number[:i] + number[i + 1] + number[i] + number[i + 2 :]
        assert not verhoeff_valid(swapped)


def test_published_examples() -> None:
    assert verhoeff_valid("2363")
    assert not verhoeff_valid("2364")
    assert luhn_valid("79927398713")
    assert not luhn_valid("79927398710")


@pytest.mark.parametrize("text", ["", "12a4", "१२३", "²"])
def test_non_ascii_digits_are_invalid(text: str) -> None:
    assert not verhoeff_valid(text)
    assert not luhn_valid(text)
