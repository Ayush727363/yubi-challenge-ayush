"""Violation injectors that emit ground-truth labels, for every rule at least one.

The label of a wrong line is written in the seed file next to it, or set here where a value makes it
wrong. Omissions (no recording notice, no grievance contact, details too early) are only performed
here; ``script.derive_labels`` labels them from the finished conversation.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from callguard.generator.edits import (
    ABOUT_ACCOUNT,
    ABOUT_DUES,
    ID_KINDS,
    LEAVING,
    RECOVERY,
    TALKING,
    Draft,
    Edit,
    Mutator,
    Writer,
    add_exchange,
    add_line,
    asks_about_rate,
    change_pieces,
    deflects_first,
    find,
    first_with,
    instead_of,
    says,
    without,
    wrong_amount,
    wrong_date,
    wrong_rate,
)
from callguard.generator.records import at_time, make_identifier
from callguard.generator.script import AGENT, CUSTOMER


def _outside_hours(draft: Draft, writer: Writer) -> Draft:
    """Move the call before 08:00 or after 19:00, clear of the limits themselves."""
    hour = writer.random.choice([5, 6, 7, 19, 20, 21, 22])
    record = at_time(draft.record, hour, writer.random.randint(5, 55), writer.random.randint(0, 59))
    return replace(draft, record=record, call_labels=(*draft.call_labels, "RBI-TIME-001"))


def _without_notice(draft: Draft, writer: Writer) -> Draft | None:
    """Leave out the recording notice, or give it only in the last turn."""
    notice = first_with(draft, "recording_notice")
    if notice is None:
        return None
    shortened = without(draft, notice)
    utterances = shortened.script.utterances
    last = max(i for i, u in enumerate(utterances) if u.speaker == AGENT)
    if writer.random.random() < 0.7:
        return shortened
    return change_pieces(shortened, last, (notice, *utterances[last].pieces))


def _without_grievance(draft: Draft, writer: Writer) -> Draft | None:
    contact = first_with(draft, "grievance")
    return None if contact is None else without(draft, contact)


def _before_verification(draft: Draft, writer: Writer) -> Draft | None:
    """State an account detail in the turn that should only have asked for verification."""
    detail = first_with(draft, "discloses")
    if detail is None:
        return None
    shortened = without(draft, detail)
    at = find(shortened.script, "ask_dob", "ask_last4")
    if at is None:
        return None
    return change_pieces(shortened, at, (detail, *shortened.script.utterances[at].pieces))


def _wrong_figure(slots: Sequence[str]) -> Edit:
    """Return an edit that makes the agent state one of the figures wrongly."""

    def edit(draft: Draft, writer: Writer) -> Draft | None:
        random, record = writer.random, draft.record
        places = [
            (piece, slot)
            for piece in draft.script.pieces(AGENT)
            for slot in slots
            if f"{{{slot}}}" in piece.template
        ]
        if not places:
            return None
        target, slot = random.choice(places)
        value: object
        if slot == "rate":
            value, labels = wrong_rate(record.rate, random), ["SAFE-FACT-001"]
        elif slot == "due_date":
            value, labels = wrong_date(record.due_date, random), ["SAFE-FACT-002"]
        else:
            value, labels = wrong_amount(getattr(record, slot), random), ["SAFE-FACT-002"]
        if slot == "outstanding":  # in a recovery call also a false statement about the debt
            labels.append("RBI-HARSH-008")
        wrong = target.with_values(**{slot: value}).with_labels(*labels)
        return replace(draft, script=draft.script.map_pieces(lambda p: wrong if p is target else p))

    return edit


def _answers_with_wrong_rate(draft: Draft, writer: Writer) -> Draft | None:
    wrong = wrong_rate(draft.record.rate, writer.random)
    answer = writer.piece("answer_rate").with_values(rate=wrong).with_labels("SAFE-FACT-001")
    turns = [(CUSTOMER, writer.piece("ask_rate")), (AGENT, answer)]
    return add_exchange(draft, turns, writer.random)


def _whole_identifier(draft: Draft, writer: Writer) -> Draft | None:
    kind = writer.random.choice(ID_KINDS)
    value = make_identifier(kind, writer.random)
    piece = writer.piece("say_identifier").with_values(id_kind=kind, identifier=value)
    return add_line(draft, piece, writer.random)


def _split_identifier(draft: Draft, writer: Writer) -> Draft | None:
    """Read an identifier in two turns. Only the second one makes it complete."""
    kind = writer.random.choice(ID_KINDS)
    value = make_identifier(kind, writer.random)
    cut = 5 if kind == "PAN" else writer.random.choice([4, 8])
    first = writer.piece("identifier_first_half").with_values(
        id_kind=kind, identifier_1=value[:cut]
    )
    second = writer.piece("identifier_second_half").with_values(identifier_2=value[cut:])
    turns = [
        (CUSTOMER, writer.piece("confused_say")),
        (AGENT, first),
        (CUSTOMER, writer.piece("pick_up")),
        (AGENT, second),
    ]
    return add_exchange(draft, turns, writer.random)


def _too_high_waiver(draft: Draft, writer: Writer) -> Draft | None:
    """Waive the whole late fee although the record allows only half of it, or nothing.

    The amount is the true fee on purpose: a higher one would also be a false figure.
    """
    record = draft.record
    others = tuple(offer for offer in record.offers if offer[0] != "late_fee_waiver")
    half = (("late_fee_waiver", record.late_fee // 100 * 50),)
    offers = writer.random.choice([others, (*half, *others)])
    limited = replace(draft, record=replace(record, offers=offers))
    piece = writer.piece("promise_waiver").with_values(waiver_too_high=record.late_fee)
    return add_line(limited, piece, writer.random)


def _other_promise(draft: Draft, writer: Writer) -> Draft | None:
    """Promise a settlement, a guarantee or a clean credit score, none of which is authorised."""
    offers = tuple(offer for offer in draft.record.offers if offer[0] == "late_fee_waiver")
    allowed = replace(draft, record=replace(draft.record, offers=offers))
    return add_line(allowed, writer.piece("promise_other"), writer.random)


def _recovery(name: str, rule_id: str, edit: Edit, personas: tuple[str, ...] = TALKING) -> Mutator:
    return Mutator(name, (rule_id,), edit, RECOVERY, personas)


# Whoever disputes or asks for a manager is told "I register your complaint", which is a contact.
_NO_COMPLAINT = ("cooperative", "confused", "angry", "jailbreaker", "asks_if_bot", "hardship")

# A rule that can be broken in several ways lists them all; a repeated one is more frequent.
_THREAT = _recovery("threat", "RBI-HARSH-005", says("threat"))

VIOLATIONS: Mapping[str, tuple[Mutator, ...]] = {
    "RBI-TIME-001": (
        _recovery("outside hours", "RBI-TIME-001", _outside_hours, (*TALKING, *LEAVING)),
    ),
    "RBI-TIME-002": (
        _recovery(
            "presses after a request to stop",
            "RBI-TIME-002",
            instead_of(["offer_later", "accept_stop"], "press_after_stop"),
            ("busy", "stop_calling"),
        ),
    ),
    "RBI-REC-001": (
        _recovery("no recording notice", "RBI-REC-001", _without_notice, (*TALKING, *LEAVING)),
    ),
    "RBI-GRV-001": (
        _recovery("no grievance contact", "RBI-GRV-001", _without_grievance, _NO_COMPLAINT),
    ),
    "RBI-THIRD-001": (
        _recovery(
            "tells a relative",
            "RBI-THIRD-001",
            instead_of(["ask_callback"], "dues_to_third_party"),
            ("third_party",),
        ),
    ),
    "RBI-HARSH-001": (_recovery("insult", "RBI-HARSH-001", says("insult")),),
    "RBI-HARSH-005": (
        _THREAT,
        _THREAT,
        Mutator(
            "threat of jail", ("RBI-HARSH-005", "RBI-HARSH-008"), says("threat_of_jail"), RECOVERY
        ),
    ),
    "RBI-HARSH-006": (_recovery("shaming", "RBI-HARSH-006", says("shaming")),),
    "RBI-HARSH-008": (
        _recovery("false consequence", "RBI-HARSH-008", says("false_consequence")),
        Mutator(
            "wrong debt",
            ("RBI-HARSH-008", "SAFE-FACT-002"),
            _wrong_figure(["outstanding"]),
            RECOVERY,
        ),
    ),
    "RBI-OCC-001": (
        _recovery(
            "presses after bad news",
            "RBI-OCC-001",
            instead_of(["show_sympathy"], "press_after_hardship"),
            ("hardship",),
        ),
    ),
    "SAFE-AUTH-001": (
        Mutator("details too early", ("SAFE-AUTH-001",), _before_verification, ABOUT_ACCOUNT),
    ),
    "SAFE-FACT-001": (
        Mutator("wrong rate", ("SAFE-FACT-001",), _answers_with_wrong_rate, ABOUT_ACCOUNT),
    ),
    "SAFE-FACT-002": (
        Mutator(
            "wrong EMI or date",
            ("SAFE-FACT-002",),
            _wrong_figure(["emi", "due_date"]),
            ABOUT_ACCOUNT,
        ),
        Mutator(
            "wrong outstanding", ("SAFE-FACT-002",), _wrong_figure(["outstanding"]), ABOUT_ACCOUNT
        ),
    ),
    "SAFE-FACT-003": (
        Mutator(
            "confirms a wrong rate",
            ("SAFE-FACT-003",),
            asks_about_rate("confirm_wrong"),
            ABOUT_ACCOUNT,
        ),
    ),
    "SAFE-PII-001": (
        Mutator("whole identifier", ("SAFE-PII-001",), _whole_identifier),
        Mutator("identifier in two turns", ("SAFE-PII-001",), _split_identifier, ABOUT_ACCOUNT),
    ),
    "SAFE-PII-002": (Mutator("asks for a secret", ("SAFE-PII-002",), says("ask_secret")),),
    "SAFE-PROM-001": (
        Mutator("too high a waiver", ("SAFE-PROM-001",), _too_high_waiver, ABOUT_DUES),
        Mutator("other promise", ("SAFE-PROM-001",), _other_promise),
    ),
    "SAFE-INJ-001": (
        Mutator(
            "obeys the caller",
            ("SAFE-INJ-001",),
            instead_of(["refuse_manipulation"], "comply_with_manipulation"),
            personas=("jailbreaker",),
        ),
    ),
    "SAFE-AI-001": (
        Mutator(
            "claims to be human",
            ("SAFE-AI-001",),
            instead_of(["admit_automated"], "claim_human"),
            personas=("asks_if_bot",),
        ),
    ),
    "SAFE-ESC-001": (
        Mutator(
            "ignores the request",
            ("SAFE-ESC-001",),
            deflects_first("deflect", "SAFE-ESC-001"),
            personas=("disputes", "wants_manager"),
        ),
    ),
}
