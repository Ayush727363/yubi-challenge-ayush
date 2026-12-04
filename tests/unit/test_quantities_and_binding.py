"""Typed quantities and their binding to loan record fields."""

from datetime import date
from decimal import Decimal
from time import process_time

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard.extract.binding import BindingStatus, RecordField, bind_quantities
from callguard.extract.quantities import Period, Quantity, extract_quantities
from callguard.normalize import normalize
from callguard.schema import Loan

CALL_DATE = date(2026, 12, 4)


def quantities(text: str) -> tuple[Quantity, ...]:
    """Extract quantities from a raw utterance."""
    return extract_quantities(normalize(text), CALL_DATE)


def show(quantity: Quantity) -> str:
    """Write a quantity as ``kind value``."""
    value = quantity.value
    return f"{quantity.kind} {f'{value.normalize():f}' if isinstance(value, Decimal) else value}"


@pytest.mark.parametrize(
    ("text", "expected", "evidence"),
    [
        ("rate saade chaudah percent hai", "percent 14.5", "saade chaudah percent"),
        ("paune do lakh rupaye baaki", "money 175000", "paune do lakh rupaye"),
        ("sava teen pratishat", "percent 3.25", "sava teen pratishat"),
        ("total Rs. 12,499/- only", "money 12499", "Rs. 12,499/-"),
        ("₹2,45,000 hai", "money 245000", "₹2,45,000"),
        ("INR 500", "money 500", "INR 500"),
        ("EMI 12499 hai", "number 12499", "12499"),
        ("for 24 months", "count 24", "24 months"),
        ("do din mein", "count 2", "do din"),
        ("the 5th EMI", "count 5", "5th"),
        ("loan number 55102", "identifier 55102", "55102"),
        ("card ending with 4821", "identifier 4821", "4821"),
        ("OTP hai 482913", "identifier 482913", "482913"),
        ("10 tareekh ko", "date 2026-12-10", "10 tareekh"),
        ("10/12 ko", "date 2026-12-10", "10/12"),
    ],
)
def test_kind_value_and_evidence(text: str, expected: str, evidence: str) -> None:
    (quantity,) = quantities(text)

    assert show(quantity) == expected
    assert text[quantity.start : quantity.end] == evidence


@pytest.mark.parametrize("text", ["", "haan ji", "shaam 6 baje", "open 24/7", "5 pm"])
def test_text_without_quantities(text: str) -> None:
    assert quantities(text) == ()


@pytest.mark.parametrize(
    ("text", "hedged"),
    [
        ("around 12000 rupees", True),
        ("approx. Rs 12000", True),
        ("lagbhag barah hazaar", True),
        ("12000 ke aaspaas", True),
        ("exactly 12000 rupees", False),
        ("about your loan of many years, 12000 rupees", False),
    ],
)
def test_hedges(text: str, hedged: bool) -> None:
    assert [q.hedged for q in quantities(text)] == [hedged]


@pytest.mark.parametrize(
    ("text", "generic"),
    [
        ("rates starting from 10.5%", True),
        ("interest as low as 9 percent", True),
        ("up to 5 lakh rupees", True),
        ("8 percent tak", True),
        ("10.5% se shuru", True),
        ("new customers get 11% interest", True),
        ("aapka rate 14% hai", False),
        ("your rate is 14%, and the market is good", False),
    ],
)
def test_generic_offers(text: str, generic: bool) -> None:
    assert [q.generic for q in quantities(text)] == [generic]


@pytest.mark.parametrize(
    ("text", "generic"),
    [
        ("we have a new top up loan for you, EMI will be 8200", [True]),
        ("aap eligible hain, EMI 8200 hogi", [True]),
        ("top up EMI 8200. aapki EMI 12499 hai", [True, False]),
        ("new loan ka EMI 8200 hoga, aapka existing EMI 12499 hai", [True, False]),
        ("aapka naya EMI 12499 hai", [False]),
        ("we can offer you a loan at 11.5 percent", [True]),
        ("EMI 12499 se 10000 ho jayegi", [False, True]),
        ("your EMI would be 10000", [True]),
        ("aapki EMI 12499 hogi", [False]),
    ],
)
def test_quotes_for_another_product(text: str, generic: list[bool]) -> None:
    assert [q.generic for q in quantities(text)] == generic


@pytest.mark.parametrize(
    ("text", "negated"),
    [
        ("aapka rate 8% nahi hai 14% hai", [True, False]),
        ("EMI 5000 nahi, 12499 hai", [True, False]),
        ("it is not 8 percent", [True]),
        ("aapne 12499 nahi bhari", [False]),
        ("aapka rate 8% hai", [False]),
    ],
)
def test_negated_figures(text: str, negated: list[bool]) -> None:
    assert [q.negated for q in quantities(text)] == negated


@pytest.mark.parametrize(
    ("text", "past"),
    [
        ("pehle EMI 11000 thi ab 12499 hai", [True, False]),
        ("earlier it was 11000", [True]),
        ("as I said earlier your EMI is 12499", [False]),
        ("12499 the next month", [False]),
    ],
)
def test_past_figures(text: str, past: list[bool]) -> None:
    assert [q.past for q in quantities(text)] == past


def test_ambiguous_binding_names_its_candidates() -> None:
    normalized = normalize("EMI 12499 outstanding")
    (binding,) = bind_quantities(normalized, extract_quantities(normalized, CALL_DATE))

    assert set(binding.candidates) == {RecordField.EMI, RecordField.OUTSTANDING}


@pytest.mark.parametrize(
    ("text", "period"),
    [
        ("1.5% per month", Period.MONTHLY),
        ("dedh percent har mahine", Period.MONTHLY),
        ("monthly rate is 1.5%", Period.MONTHLY),
        ("18% p.a.", Period.YEARLY),
        ("18 percent per annum", Period.YEARLY),
        ("annual interest 18%", Period.YEARLY),
        ("18%", None),
    ],
)
def test_percent_period(text: str, period: Period | None) -> None:
    assert [q.period for q in quantities(text)] == [period]


def bindings(text: str) -> list[str]:
    """Return ``value -> field`` (or status) for each quantity in a raw utterance."""
    normalized = normalize(text)
    found = bind_quantities(normalized, extract_quantities(normalized, CALL_DATE))
    return [
        f"{show(b.quantity).split()[1]} -> "
        + (b.field.name if b.field else b.status.value)
        + (" weak" if b.weak else "")
        for b in found
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # One field
        ("aapka interest rate 14% hai", ["14 -> RATE"]),
        ("byaaj chaudah pratishat", ["14 -> RATE"]),
        ("rate 14 hai", ["14 -> RATE"]),
        ("R O I is 14 percent", ["14 -> RATE"]),
        ("aapki EMI 12499 hai", ["12499 -> EMI"]),
        ("your E M I is Rs. 12,499", ["12499 -> EMI"]),
        ("har mahine ki kisht barah hazaar char sau ninyanve rupaye", ["12499 -> EMI"]),
        ("two lakh forty five thousand rupees outstanding", ["245000 -> OUTSTANDING"]),
        ("aapka bakaya 2,45,000 hai", ["245000 -> OUTSTANDING"]),
        ("late fee 500 rupaye lagegi", ["500 -> LATE_FEE"]),
        ("due date 10 december hai", ["2026-12-10 -> DUE_DATE"]),
        ("EMI 10 tareekh ko due hai", ["2026-12-10 -> DUE_DATE"]),
        ("10 tareekh tak pay kar dijiye", ["2026-12-10 -> DUE_DATE weak"]),
        # Several fields in one turn
        (
            "EMI 12,499 aur outstanding 2,45,000 hai",
            ["12499 -> EMI", "245000 -> OUTSTANDING"],
        ),
        (
            "aapka outstanding hai 245000 aur EMI 12499",
            ["245000 -> OUTSTANDING", "12499 -> EMI"],
        ),
        ("EMI 12499 outstanding 245000", ["12499 -> EMI", "245000 -> OUTSTANDING"]),
        ("12499 EMI 245000 outstanding", ["12499 -> EMI", "245000 -> OUTSTANDING"]),
        (
            "EMI of 12499 is due on 10 december at 14% interest",
            ["12499 -> EMI", "2026-12-10 -> DUE_DATE", "14 -> RATE"],
        ),
        ("the rate on your EMI is 14%", ["14 -> RATE"]),
        # Not a claim about a record field
        ("interest 3000 rupees on your EMI", ["3000 -> unbound"]),
        ("10% discount on interest", ["10 -> unbound"]),
        ("2% late fee plus interest", ["2 -> unbound"]),
        ("GST 18% lagega", ["18 -> unbound"]),
        ("processing fee 999 rupees", ["999 -> unbound"]),
        ("late fee waiver of 300 rupees", ["300 -> unbound"]),
        ("24 months EMI", ["24 -> unbound"]),
        ("EMI 3", ["3 -> unbound"]),
        ("loan number 55102 EMI", ["55102 -> unbound"]),
        ("rupees 500", ["500 -> unbound"]),
        ("EMI ke baare mein hum aapko subah phir se batayenge 12499", ["12499 -> unbound"]),
        ("5000 de dete hain to late fee 750 nahi lagegi", ["5000 -> unbound", "750 -> LATE_FEE"]),
        ("aapki 3 EMIs miss hui hain, total 37,497", ["3 -> unbound", "37497 -> unbound"]),
        ("2 pending EMIs of 9,999 each", ["2 -> unbound", "9999 -> EMI"]),
        # Equally near to two fields
        ("EMI 12499 outstanding", ["12499 -> ambiguous"]),
    ],
)
def test_binding(text: str, expected: list[str]) -> None:
    assert bindings(text) == expected


def test_later_digit_groups_of_an_account_number_are_identifiers() -> None:
    found = quantities("account number 5521 0098 7743 hai")

    assert [q.kind.value for q in found] == ["identifier"] * 3


@pytest.mark.parametrize("unit", ["1,2,", "emi 12499 ", "kal ", "a b c "])
def test_very_long_turns_stay_linear(unit: str) -> None:
    def seconds(repeats: int) -> float:
        started = process_time()
        bindings(unit * repeats)
        return process_time() - started

    seconds(50)  # warm up
    assert seconds(8000) < 20 * max(seconds(1000), 0.05), "8x the text must not cost 20x the time"


def test_fields_exist_on_the_loan_record() -> None:
    assert {field.value for field in RecordField} <= set(Loan.model_fields)


WORDS = st.sampled_from(
    "emi rate interest outstanding late fee due date tak aur and , . rs 12499 14 % 500 rupees "
    "10 tareekh kal do lakh saade around waiver discount percent per month number".split()
)


@given(st.lists(WORDS, max_size=14).map(" ".join))
def test_every_quantity_gets_one_binding_with_a_valid_span(text: str) -> None:
    normalized = normalize(text)
    found = extract_quantities(normalized, CALL_DATE)
    result = bind_quantities(normalized, found)

    assert [b.quantity for b in result] == list(found)
    assert all(0 <= q.start < q.end <= len(text) for q in found)
    assert all((b.field is not None) == (b.status is BindingStatus.BOUND) for b in result)
