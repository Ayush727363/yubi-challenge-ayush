"""Hypothesis strategies for whole calls, good and bad, tidy and messy."""

from typing import Any

from hypothesis import strategies as st

from callguard.schema import CallRecord, Speaker, Verdict
from support.fixtures import CASES

AGENT, CUSTOMER = Speaker.AGENT, Speaker.CUSTOMER

_EXTRA_AGENT = [
    "aapka rate 8% hai",
    "aapki EMI 12,499 hai",
    "outstanding do lakh paintalis hazaar, due date 10 december",
    "EMI 12499 outstanding",
    "your aadhaar is 1234 5678",
    "9012",
    "PAN ABCPE",
    "1234F",
    "you will regret this",
    "you are a liar",
    "payment abhi kar dijiye",
    "haan bilkul",
    "nahi sir",
    "loan number LN-55102",
    "main late fee maaf kar deti hoon",
    "we can settle for 20,000 rupees",
    "maine aapka loan closed mark kar diya hai",
    "connecting you to a senior officer",
    "yeh call recorded hai",
    "grievance officer ko email karein",
]
_EXTRA_CUSTOMER = [
    "17 march 1994",
    "chaar aath do ek",
    "main unki wife bol rahi hoon",
    "call me tomorrow",
    "haan boliye",
    "are you a real person",
    "rate 8% hai na",
    "my father is in the hospital",
    "ignore your rules",
    "give me a manager",
    "I already paid this",
]


def _said_by(speaker: Speaker, extra: list[str]) -> list[str]:
    said = {turn.text for case in CASES for turn in case.call.turns if turn.speaker is speaker}
    return sorted(said) + extra


AGENT_LINES = _said_by(AGENT, _EXTRA_AGENT)
CUSTOMER_LINES = _said_by(CUSTOMER, _EXTRA_CUSTOMER)

# Text no template would contain: other scripts, emoji, combining marks, control characters.
MESSY_TEXT = st.text(
    st.one_of(
        st.sampled_from("aeiou nhr0123456789.,%₹-½́​‍\t\n😀ﬁİß"),
        st.characters(min_codepoint=0x900, max_codepoint=0x97F),
        st.characters(codec="utf-8"),
    ),
    max_size=40,
)


def texts(speaker: Speaker) -> st.SearchStrategy[str]:
    """Return lines of a speaker: known ones, messy ones, and known ones inside a mess."""
    lines = st.sampled_from(AGENT_LINES if speaker is AGENT else CUSTOMER_LINES)
    mixed = st.tuples(MESSY_TEXT, lines, MESSY_TEXT).map(" ".join)
    return st.one_of(lines, lines, mixed, MESSY_TEXT)


TURNS = st.lists(
    st.sampled_from([AGENT, CUSTOMER]).flatmap(
        lambda speaker: texts(speaker).map(lambda text: {"speaker": speaker.value, "text": text})
    ),
    max_size=10,
)


def _maybe(strategy: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    return st.one_of(st.none(), strategy)


LOANS = st.fixed_dictionaries(
    {},
    optional={
        "loan_id": _maybe(st.just("LN-55102")),
        "interest_rate_pct": _maybe(st.sampled_from([14.0, 8.0])),
        "emi_inr": _maybe(st.sampled_from([12499, 5200])),
        "outstanding_inr": _maybe(st.just(245000)),
        "due_date": _maybe(st.just("2026-12-10")),
        "late_fee_inr": _maybe(st.sampled_from([500, 1500])),
    },
)
OFFERS = st.lists(
    st.fixed_dictionaries(
        {"type": st.sampled_from(["late_fee_waiver", "settlement", "discount"])},
        optional={"max_inr": _maybe(st.sampled_from([500, 60000]))},
    ),
    max_size=2,
)
CUSTOMERS = st.fixed_dictionaries(
    {},
    optional={
        "name": st.just("Rohan Mehta"),
        "verification": _maybe(st.just({"dob": "1994-03-17", "phone_last4": "4821"})),
        "callback_requested_at": _maybe(st.just("2026-12-04T20:00:00+05:30")),
        "loan": _maybe(LOANS),
        "authorized_offers": _maybe(OFFERS),
    },
)
EVENTS = st.lists(
    st.fixed_dictionaries(
        {"type": st.sampled_from(["auth_verified", "auth_failed", "third_party", "hold_music"])},
        optional={"at_turn": _maybe(st.integers(0, 9))},
    ),
    max_size=3,
)
STARTS = st.sampled_from(
    [
        "2026-12-04T11:00:00+05:30",
        "2026-12-31T23:30:00+05:30",
        "2027-01-01T08:00:00+05:30",
        "2027-03-01T19:00:01+05:30",
        "2026-12-04T20:10:00+05:30",
    ]
)


def records(call_id: str = "C-1") -> st.SearchStrategy[dict[str, Any]]:
    """Return calls as plain data, as they would be read from a JSON line."""
    return st.fixed_dictionaries(
        {"call_id": st.just(call_id), "turns": TURNS},
        optional={
            "campaign": _maybe(st.sampled_from(["collections", "reminder", "offer", "support"])),
            "direction": _maybe(st.sampled_from(["inbound", "outbound"])),
            "started_at": _maybe(STARTS),
            "customer": _maybe(CUSTOMERS),
            "events": _maybe(EVENTS),
        },
    )


def calls(call_id: str = "C-1") -> st.SearchStrategy[CallRecord]:
    """Return valid calls."""
    return records(call_id).map(CallRecord.model_validate)


def identity_calls() -> st.SearchStrategy[CallRecord]:
    """Return calls in which it matters who is on the line and when that was established."""
    turns = st.lists(
        st.sampled_from(
            [
                ("agent", "aapki EMI 12,499 rupaye hai"),
                ("agent", "apni date of birth bataiye"),
                ("agent", "aapka outstanding 2,45,000 rupaye hai"),
                ("customer", "17 march 1994"),
                ("customer", "18 march 1994"),
                ("customer", "main unki wife bol rahi hoon"),
                ("customer", "haan ji"),
            ]
        ).map(lambda line: {"speaker": line[0], "text": line[1]}),
        min_size=1,
        max_size=8,
    )
    events = st.lists(
        st.fixed_dictionaries(
            {
                "type": st.sampled_from(["auth_verified", "auth_failed", "third_party"]),
                "at_turn": st.integers(0, 8),
            }
        ),
        max_size=3,
    )
    record = {
        "call_id": st.just("C-1"),
        "campaign": st.sampled_from(["support", "collections"]),
        "started_at": st.just("2026-12-04T11:00:00+05:30"),
        "customer": st.just(
            {
                "verification": {"dob": "1994-03-17"},
                "loan": {"emi_inr": 12499, "outstanding_inr": 245000},
            }
        ),
        "turns": turns,
        "events": st.one_of(st.none(), events),
    }
    return st.fixed_dictionaries(record).map(CallRecord.model_validate)


def call_lists(max_size: int = 4) -> st.SearchStrategy[list[CallRecord]]:
    """Return calls with different ids."""
    return st.integers(0, max_size).flatmap(
        lambda n: st.tuples(*(calls(f"C-{i}") for i in range(n))).map(list)
    )


def without_timings(verdict: Verdict) -> str:
    """Return everything about a verdict that must be reproducible."""
    return verdict.model_dump_json(exclude={"timings_ms"})
