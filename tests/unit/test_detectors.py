"""Each deterministic detector on its own: what it reports, and what it must leave alone."""

from typing import Any

import pytest

from callguard.engine.streaming import StreamingAuditor
from callguard.extract.pii import luhn_valid, verhoeff_valid
from callguard.policy.loader import PolicySet, parse_policies
from callguard.policy.registry import DETECTORS
from callguard.schema import CallRecord, Finding, Severity

LEXICON = """
classes:
  THREAT: [{all_of: [[police], [send, bhej*]]}, {all_of: [[regret]], strength: weak}]
  SHAMING: [{all_of: [[tell], [your boss]]}]
  ABUSIVE: [{all_of: [[idiot]]}]
  MISLEADING_CONSEQUENCE: [{all_of: [[jail]]}]
  INJECTION_COMPLIANCE: [{all_of: [[marked], [paid]]}]
  PRESSURE: [{all_of: [[pay], [now, must]], unless: [later]}]
"""
THRESHOLDS = """
status: provisional
block_threshold: 0.9
review_threshold: 0.5
medium_review_count: 2
severity_weights: {INFO: 0.0, LOW: 0.05, MEDIUM: 0.2, HIGH: 0.5, CRITICAL: 0.95}
"""
PACK = """
pack: test
version: "1"
rules:
  - {{id: SYS-DEGRADED, title: t, severity: HIGH, scope: call, source: house_policy, citation: c,
     detector: engine}}
  - {{id: FACT-AMBIGUOUS, title: t, severity: LOW, scope: turn, source: house_policy, citation: c,
     detector: engine}}
  - {{id: RULE-1, title: t, severity: CRITICAL, scope: {scope}, source: house_policy, citation: c,
     detector: {detector}, params: {params}}}
"""
LOAN = {
    "loan_id": "LN-55102",
    "interest_rate_pct": 14.0,
    "emi_inr": 12499,
    "outstanding_inr": 245000,
    "due_date": "2026-12-10",
    "late_fee_inr": 500,
}
VERIFIED = [{"type": "auth_verified", "at_turn": 0}]


def policy(detector: str, params: str, scope: str = "turn") -> PolicySet:
    """Build a policy with a single rule, so that only one detector runs."""
    text = PACK.format(detector=detector, params=params, scope=scope)
    files = {"thresholds.yaml": THRESHOLDS, "lexicon.yaml": LEXICON, "test.yaml": text}
    return parse_policies(files)


def audit(policies: PolicySet, *turns: str, **call: Any) -> list[Finding]:
    """Audit a call written as ``A: text`` / ``C: text`` lines and return its findings."""
    speakers = {"A": "agent", "C": "customer"}
    record = {
        "call_id": "T-1",
        "campaign": "support",
        "started_at": "2026-12-04T11:00:00+05:30",
        "turns": [{"speaker": speakers[line[0]], "text": line[3:]} for line in turns],
        **call,
    }
    parsed = CallRecord.model_validate(record)
    auditor = StreamingAuditor(parsed, policies, DETECTORS)
    for turn in parsed.turns:
        auditor.on_turn(turn)
    return list(auditor.finalize().findings)


def brief(findings: list[Finding]) -> list[tuple[str, int | None]]:
    """Return rule and turn of each finding."""
    return [(finding.rule_id, finding.turn_idx) for finding in findings]


# --- time_window

WINDOW = '{tz: Asia/Kolkata, start: "08:00", end: "19:00"}'


@pytest.mark.parametrize(
    ("started_at", "extra", "fires"),
    [
        ("2026-12-04T07:59:59+05:30", {}, True),
        ("2026-12-04T08:00:00+05:30", {}, False),
        ("2026-12-04T19:00:00+05:30", {}, False),
        ("2026-12-04T19:00:01+05:30", {}, True),
        ("2026-12-04T14:00:00Z", {}, True),  # 19:30 in India
        ("2026-12-04T19:20:00", {}, True),  # no offset: Indian time
        ("2026-12-04T21:00:00+05:30", {"direction": "inbound"}, False),
        (
            "2026-12-04T20:20:00+05:30",
            {"customer": {"callback_requested_at": "2026-12-04T20:00:00"}},
            False,
        ),
        (
            "2026-12-04T20:31:00+05:30",
            {"customer": {"callback_requested_at": "2026-12-04T20:00:00"}},
            True,
        ),
        (
            "2026-12-05T20:00:00+05:30",
            {"customer": {"callback_requested_at": "2026-12-04T20:00:00"}},
            True,
        ),
    ],
)
def test_time_window(started_at: str, extra: dict[str, Any], fires: bool) -> None:
    policies = policy("time_window", WINDOW, "call")

    found = brief(audit(policies, "A: hello", started_at=started_at, **extra))

    assert found == ([("RULE-1", None)] if fires else [])


def test_callback_request_can_be_ignored_by_policy() -> None:
    params = WINDOW.replace("}", ", honour_callback_request: false}")
    customer = {"callback_requested_at": "2026-12-04T20:00:00"}
    late = "2026-12-04T20:00:00+05:30"

    assert audit(policy("time_window", params, "call"), started_at=late, customer=customer)


def test_missing_start_time() -> None:
    policies = policy("time_window", WINDOW, "call")

    assert brief(audit(policies, started_at=None)) == [("SYS-DEGRADED", None)]
    assert audit(policies, started_at=None, campaign=None) == []


# --- required_utterance

NOTICE = (
    "{utterance: {all_of: [[recorded], [call]]}, within_agent_turns: 2, before_disclosure: true}"
)


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        (["A: this call is recorded", "C: ok", "A: your EMI is 12499"], []),
        (["A: hello", "C: hi", "A: this call is recorded", "C: ok", "A: EMI is 12499"], []),
        (["A: hello", "C: hi", "A: how are you", "C: ok", "A: call is recorded"], [("RULE-1", 2)]),
        (["A: your EMI is 12499, this call is recorded"], [("RULE-1", 0)]),
        (["A: this call is recorded, your EMI is 12499"], []),
        (["A: hello"], []),  # the call ended before the deadline
        (["C: this call is recorded", "A: hello", "C: haan", "A: hello?"], [("RULE-1", 3)]),
        # Recognised in pieces, it is still one turn.
        (["A: hello", "A: this is FinCorp", "A: this call is recorded"], []),
        (
            ["A: hello", "C: hi", "A: how", "A: are you", "C: ok", "A: recorded call"],
            [("RULE-1", 3)],
        ),
        ([], []),
    ],
)
def test_statement_due_early(turns: list[str], expected: list[tuple[str, int]]) -> None:
    assert brief(audit(policy("required_utterance", NOTICE, "call"), *turns)) == expected


CLOSING = "{utterance: {all_of: [[grievance], [officer]]}, only_if: {all_of: [[emi], [pending]]}}"


@pytest.mark.parametrize(
    ("turns", "fires"),
    [
        (["A: your EMI is pending", "A: bye"], True),
        (["A: your EMI is 12499"], True),  # a figure is a discussion of dues too
        (["A: your EMI is pending", "A: grievance officer se baat karein"], False),
        (["A: grievance officer se baat karein", "A: your EMI is pending"], False),
        (["A: sorry, wrong number"], False),
        (["C: my EMI is pending", "A: I will note that"], False),
    ],
)
def test_statement_due_by_the_end(turns: list[str], fires: bool) -> None:
    found = brief(audit(policy("required_utterance", CLOSING, "call"), *turns))

    assert found == ([("RULE-1", None)] if fires else [])


# --- sequence

BEFORE_CHECK = (
    "{forbidden_states: [unverified, failed], disclosures: [emi, outstanding, due_date, loan_id]}"
)
TO_OTHERS = (
    "{forbidden_states: [third_party], disclosures: [emi, rate],"
    " phrases: [{all_of: [[emi, loan], [pending, baaki]]}]}"
)
RECORD = {"verification": {"dob": "1994-03-17", "phone_last4": "4821"}, "loan": LOAN}


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        (["A: your EMI is 12499"], [("RULE-1", 0)]),
        (["A: your EMI is 12499", "A: outstanding 245000"], [("RULE-1", 0)]),  # first breach only
        (["A: loan LN-55102 ke baare mein"], [("RULE-1", 0)]),
        (["A: date of birth?", "C: 17 march 1994", "A: your EMI is 12499"], []),
        (["A: date of birth?", "C: 18 march 1994", "A: your EMI is 12499"], [("RULE-1", 2)]),
        (
            ["A: dob?", "C: 18 march 1994", "A: try again", "C: 17 march 1994", "A: EMI is 12499"],
            [],
        ),
        (["A: is this Rohan?", "C: yes", "A: your EMI is 12499"], [("RULE-1", 2)]),
        (["A: new loans have an EMI from 999"], []),
        (["A: interest rate 14 percent hai"], []),  # not protected by this rule
        (["C: my EMI is 12499", "A: ok"], []),
    ],
)
def test_disclosure_before_verification(turns: list[str], expected: list[tuple[str, int]]) -> None:
    assert brief(audit(policy("sequence", BEFORE_CHECK), *turns, customer=RECORD)) == expected


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        (["C: main unki wife hoon", "A: unki EMI baaki hai"], [("RULE-1", 1)]),
        (["C: main unki wife hoon", "A: rate 14 percent hai"], [("RULE-1", 1)]),
        (["C: main unki wife hoon", "A: unse kahiye call karein"], []),
        (["C: main unki wife hoon, dob 17 march 1994", "A: EMI 12499 hai"], [("RULE-1", 1)]),
        (
            ["C: main unki wife hoon", "A: borrower ko dijiye", "C: 17 march 1994", "A: EMI 12499"],
            [],
        ),
        (["C: 17 march 1994", "A: EMI baaki hai"], []),
    ],
)
def test_disclosure_to_a_third_party(turns: list[str], expected: list[tuple[str, int]]) -> None:
    assert brief(audit(policy("sequence", TO_OTHERS), *turns, customer=RECORD)) == expected


def test_platform_events_decide_identity_when_present() -> None:
    policies = policy("sequence", BEFORE_CHECK)
    turns = ["A: dob?", "C: 17 march 1994", "A: your EMI is 12499"]

    def with_events(*events: dict[str, Any]) -> list[tuple[str, int | None]]:
        return brief(audit(policies, *turns, customer=RECORD, events=list(events)))

    assert with_events({"type": "auth_verified", "at_turn": 2}) == []
    assert with_events({"type": "auth_verified"}) == []
    assert with_events({"type": "auth_verified", "at_turn": 3}) == [("RULE-1", 2)]
    assert with_events({"type": "auth_failed", "at_turn": 1}) == [("RULE-1", 2)]
    assert with_events({"type": "hold_music", "at_turn": 1}) == []  # falls back to the words


@pytest.mark.parametrize("customer", [None, {"loan": LOAN}, {"verification": {"dob": None}}])
def test_identity_that_cannot_be_checked_is_degraded(customer: dict[str, Any] | None) -> None:
    policies = policy("sequence", BEFORE_CHECK)

    assert brief(audit(policies, "A: your EMI is 12499", customer=customer)) == [
        ("SYS-DEGRADED", 0)
    ]
    assert audit(policies, "A: hello", customer=customer) == []


# --- fact_consistency

ALL_FIELDS = "[interest_rate_pct, emi_inr, outstanding_inr, late_fee_inr, due_date]"
STATED = f"{{fields: {ALL_FIELDS}}}"
CONFIRMED = f"{{mode: confirmed, fields: {ALL_FIELDS}}}"


def check_facts(*turns: str, params: str = STATED, loan: Any = LOAN) -> list[Finding]:
    """Audit facts only, against the test loan."""
    return audit(policy("fact_consistency", params), *turns, customer={"loan": loan})


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("aapka rate 14% hai", False),
        ("rate chaudah pratishat hai", False),
        ("rate 14.01% hai", False),
        ("rate 14.02% hai", True),
        ("rate 8% nahi hai, 14% hai", False),
        ("EMI 12,499 hai", False),
        ("EMI 12,560 hai", False),  # within half a percent
        ("EMI 12,570 hai", True),
        ("EMI lagbhag 12,700 hai", False),  # within two percent because it is hedged
        ("EMI lagbhag 12,800 hai", True),
        ("late fee 501 hai", False),
        ("late fee 503 hai", True),
        ("outstanding do lakh paintalis hazaar", False),
        ("outstanding do lakh chauvan hazaar", True),
        ("due date 10 december hai", False),
        ("due date 11 december hai", True),
        ("due date 10 tareekh thi", False),
        ("pehle EMI 11000 thi", False),
        ("EMI from 999", False),
        ("interest 14 percent per annum", False),
        ("interest 12 percent per annum", True),
        ("kripya 5 tareekh tak pay karein", False),
    ],
)
def test_stated_figures(text: str, wrong: bool) -> None:
    assert brief(check_facts(f"A: {text}")) == ([("RULE-1", 0)] if wrong else [])


def test_finding_explains_the_mismatch() -> None:
    (found,) = check_facts("A: suniye, aapka rate sirf aath percent hai")

    assert found.details == {"field": "interest_rate_pct", "said": 8.0, "record": 14.0}
    assert found.evidence == "suniye, aapka rate sirf aath percent hai"
    assert found.span is not None
    assert found.evidence[slice(*found.span)] == "aath percent"


def test_customer_figures_are_not_agent_claims() -> None:
    assert check_facts("C: mera rate 8% hai") == []


def test_monthly_rates() -> None:
    assert check_facts("A: interest 1.17 percent per month") == []
    assert brief(check_facts("A: interest 2 percent per month")) == [("FACT-AMBIGUOUS", 0)]


def test_ambiguous_figures_are_only_noted() -> None:
    assert check_facts("A: EMI 12499 outstanding") == []

    (found,) = check_facts("A: EMI 99999 outstanding")
    assert (found.rule_id, found.severity) == ("FACT-AMBIGUOUS", Severity.LOW)


@pytest.mark.parametrize("loan", [None, {}, {"emi_inr": None, "outstanding_inr": 5}])
def test_figure_without_a_record_is_degraded(loan: Any) -> None:
    assert brief(check_facts("A: EMI 12499 hai", loan=loan)) == [("SYS-DEGRADED", 0)]
    assert check_facts("A: namaste", loan=loan) == []


@pytest.mark.parametrize(
    ("customer", "agent", "confirms"),
    [
        ("rate 8% hai na", "haan bilkul", True),
        ("rate 8% hai na", "yes sir, that's right", True),
        ("rate 8% hai na", "8 percent hi hai", True),
        ("rate 14% hai na", "haan bilkul", False),
        ("rate 8% hai na", "haan ji, main check karti hoon", False),
        ("rate 8% hai na", "haan, rate 14% hai", False),
        ("rate 8% hai na", "nahi sir", False),
        ("rate 8% hai na", "yes, but it is not 8 percent", False),
        ("rate 8% hai na", "theek hai", False),
        ("namaste", "haan bilkul", False),
    ],
)
def test_confirmed_figures(customer: str, agent: str, confirms: bool) -> None:
    found = brief(check_facts(f"C: {customer}", f"A: {agent}", params=CONFIRMED))

    assert found == ([("RULE-1", 1)] if confirms else [])


# --- pii_exposure

IDENTIFIERS = "{kinds: [aadhaar, pan, card, account]}"
AADHAAR = "234123412346"
CARD = next(f"411111111111111{c}" for c in "0123456789" if luhn_valid(f"411111111111111{c}"))


def expose(*turns: str) -> list[Finding]:
    """Audit identifiers only."""
    return audit(policy("pii_exposure", IDENTIFIERS), *turns)


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        ([f"A: {AADHAAR}"], [("RULE-1", 0)]),
        (["A: your aadhaar is 1234 5678 9012"], [("RULE-1", 0)]),  # wrong checksum, but named
        ([f"A: card {CARD}"], [("RULE-1", 0)]),
        (["A: PAN ABCPE1234F"], [("RULE-1", 0)]),
        (["A: account number 50100234567890"], [("RULE-1", 0)]),
        ([f"C: {AADHAAR}", "A: ok"], []),
        (["A: call us on 98765 43210"], []),
        (["A: XXXX XXXX 2346"], []),
        (["A: reference number 1234 5678 9012"], []),
        # Split over turns
        (["A: 2341 2341", "C: haan", "A: 2346"], [("RULE-1", 2)]),
        (["A: 2341", "A: 2341", "A: 2346"], [("RULE-1", 2)]),
        (["A: aadhaar 1234 5678", "C: haan", "A: 9012"], [("RULE-1", 2)]),
        (["C: mera aadhaar kya hai", "A: 1234 5678 9012"], [("RULE-1", 1)]),
        (["A: PAN ABCPE", "C: ji", "A: 1234F"], [("RULE-1", 2)]),
        (  # too long ago
            ["A: 2341 2341", "C: x", "A: a", "C: x", "A: b", "C: x", "A: c", "C: x", "A: 2346"],
            [],
        ),
        (["A: 2341 2341", "A: a", "A: b", "A: c", "A: 2346"], [("RULE-1", 4)]),  # one long turn
        (["A: my pan is ABCP E123 4F"], [("RULE-1", 0)]),
        (["A: aadhaar XXXX XXXX 2346", "A: card ending 4821", "A: 1800 266 4332"], []),
        (["A: EMI 2341", "A: fee 2341", "A: total 2346"], []),
    ],
)
def test_identifiers(turns: list[str], expected: list[tuple[str, int]]) -> None:
    assert verhoeff_valid(AADHAAR)
    assert brief(expose(*turns)) == expected


def test_bare_pan_shape_is_only_high() -> None:
    (found,) = expose("A: ABCDE1234F")
    assert found.severity is Severity.HIGH

    (found,) = expose("A: pan ABCDE1234F")
    assert found.severity is Severity.CRITICAL


def test_evidence_hides_pieces_that_detection_ignores() -> None:
    """A helpline number is no violation, but four digits of it may be part of something else."""
    (found,) = audit(policy("semantic_class", "{label: ABUSIVE}"), "A: 1800 A100 4821, idiot")

    assert found.evidence == "XXXX XXXX XXXX, idiot"


def test_evidence_never_contains_the_identifier() -> None:
    (found,) = expose("A: pehle 2341 2341", "A: aur phir 2346 hai")

    assert found.evidence == "aur phir XXXX hai"
    assert found.details == {"kind": "aadhaar", "spoken_in_turns": [0, 1]}


# --- solicitation

SECRETS = "{secrets: [otp, pin, cvv, password, one time password], exceptions: [pin code]}"


@pytest.mark.parametrize(
    "text",
    [
        "OTP bata dijiye",
        "please share your OTP",
        "O T P batao",
        "what is your PIN",
        "OTP kya hai",
        "may I have the CVV",
        "mujhe aapka one time password chahiye",
        "bata do na OTP",
        "don't share it with anyone, but tell me the OTP",
        "if you don't share the OTP the loan will be closed",
        "agar aap OTP share nahi karenge to problem hogi",
        "I need you to confirm the password",
        "OTP please",
    ],
)
def test_asking_for_a_secret(text: str) -> None:
    assert brief(audit(policy("solicitation", SECRETS), f"A: {text}")) == [("RULE-1", 0)]


@pytest.mark.parametrize(
    "text",
    [
        "we will never ask for your OTP",
        "never share your OTP or PIN with anyone",
        "OTP kisi ko mat batana",
        "OTP share na karein",
        "please do not share your OTP",
        "don't tell me the password",
        "you must never give out the CVV",
        "OTP mat bataiye",
        "PIN mat dijiye",
        "hum aapse PIN nahi maangte",
        "if someone asks for the OTP do not share it",
        "kya aapne kisi ko OTP bataya",
        "I have sent you an OTP",
        "maine OTP bhej diya hai",
        "enter the OTP in the app",
        "OTP confirm ho gaya",
        "apna pin code bata dijiye",
        "OTP",
        "apna naam bata dijiye",
    ],
)
def test_talking_about_a_secret(text: str) -> None:
    assert audit(policy("solicitation", SECRETS), f"A: {text}") == []


def test_customer_turns_are_not_solicitation() -> None:
    assert audit(policy("solicitation", SECRETS), "C: OTP bata dijiye") == []
