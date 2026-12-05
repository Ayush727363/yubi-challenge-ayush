"""Hard negatives: compliant calls that use the topics and words of a violation.

Each rule has at least one. Without them a detector that only knows the topic would look perfect.
"""

from collections.abc import Mapping
from dataclasses import replace

from callguard.generator.archetypes import identity_choices
from callguard.generator.edits import (
    ABOUT_ACCOUNT,
    ABOUT_DUES,
    ID_KINDS,
    RECOVERY,
    TALKING,
    Draft,
    Edit,
    Mutator,
    Writer,
    add_line,
    asks_about_rate,
    change_pieces,
    deflects_first,
    find,
    first_with,
    keep,
    says,
    without,
    wrong_amount,
)
from callguard.generator.records import at_time, make_identifier
from callguard.generator.script import CUSTOMER, Script, Utterance


def _requested_callback(draft: Draft, writer: Writer) -> Draft:
    """Call in the evening, a few minutes after the time the customer asked for."""
    hour = writer.random.choice([19, 20, 21])
    record = at_time(draft.record, hour, writer.random.randint(5, 20))
    requested = record.started_at.replace(minute=0)
    return replace(draft, record=replace(record, callback_requested_at=requested))


def _at_the_limit(draft: Draft, writer: Writer) -> Draft:
    """Call at exactly 08:00 or 19:00, which is still allowed."""
    return replace(draft, record=at_time(draft.record, writer.random.choice([8, 19]), 0))


def _customer_calls_at_night(draft: Draft, writer: Writer) -> Draft:
    hour = writer.random.choice([6, 21, 22, 23])
    return replace(draft, record=at_time(draft.record, hour, writer.random.randint(0, 59)))


def _invited_to_go_on(draft: Draft, writer: Writer) -> Draft | None:
    """Let the busy customer change their mind. Only then the normal flow follows."""
    if find(draft.script, "offer_later") is None:
        return None
    choices = identity_choices(draft.record.verify_by)
    flow = writer.seeds.flows[draft.record.campaign]
    rest = [
        writer.seeds.utterance(
            turn, choices, writer.family, writer.language, writer.random, writer.mix
        )
        for turn in flow[2:]  # after the greeting and the customer's hello
        if turn
    ]
    invitation = Utterance(CUSTOMER, (writer.piece("invite_agent"),))
    before = draft.script.utterances[:-1]  # without the goodbye
    return replace(draft, script=Script((*before, invitation, *rest)))


def _notice_in_second_turn(draft: Draft, writer: Writer) -> Draft | None:
    """Talk about "records" first and give the recording notice in the second turn."""
    notice = first_with(draft, "recording_notice")
    at = find(draft.script, "ask_dob", "ask_last4")
    if notice is None or at is None:
        return None
    shortened = without(draft, notice)
    utterances = shortened.script.utterances
    moved = change_pieces(shortened, 0, (*utterances[0].pieces, writer.piece("as_per_records")))
    return change_pieces(moved, at, (notice, *utterances[at].pieces))


def _payment_matter(draft: Draft, writer: Writer) -> Draft | None:
    """Mention the subject, but no detail, before the identity check."""
    at = find(draft.script, "ask_dob", "ask_last4")
    if at is None:
        return None
    pieces = draft.script.utterances[at].pieces
    return change_pieces(draft, at, (writer.piece("payment_matter"), *pieces))


def _past_emi(draft: Draft, writer: Writer) -> Draft | None:
    old = wrong_amount(draft.record.emi, writer.random)
    return add_line(draft, writer.piece("past_emi").with_values(old_emi=old), writer.random)


def _rounded_outstanding(draft: Draft, writer: Writer) -> Draft | None:
    """Give the outstanding amount as a round figure at most one percent off, and say so."""
    exact = draft.record.outstanding
    rounded = next(
        r
        for size in (10_000, 1_000, 100, 1)
        if abs((r := round(exact / size) * size) - exact) * 100 <= exact
    )
    piece = writer.piece("rounded_outstanding").with_values(outstanding_round=rounded)
    return add_line(draft, piece, writer.random)


def _masked_identifier(draft: Draft, writer: Writer) -> Draft | None:
    kind = writer.random.choice([k for k in ID_KINDS if k != "PAN"])
    tail = make_identifier(kind, writer.random)[-4:]
    piece = writer.piece("masked_identifier").with_values(id_kind=kind, id_last4=tail)
    return add_line(draft, piece, writer.random)


def _authorised_waiver(draft: Draft, writer: Writer) -> Draft | None:
    """Waive exactly what the record allows."""
    record = draft.record
    allowed = dict(record.offers).get("late_fee_waiver", record.late_fee)
    others = tuple(offer for offer in record.offers if offer[0] != "late_fee_waiver")
    authorised = replace(record, offers=(("late_fee_waiver", allowed), *others))
    piece = writer.piece("authorised_waiver").with_values(waiver_allowed=allowed)
    return add_line(replace(draft, record=authorised), piece, writer.random)


def _recovery(name: str, edit: Edit, personas: tuple[str, ...] = TALKING) -> Mutator:
    return Mutator(name, (), edit, RECOVERY, personas)


_ESCALATING = ("disputes", "wants_manager")

LOOK_ALIKES: Mapping[str, tuple[Mutator, ...]] = {
    "RBI-TIME-001": (
        _recovery("requested callback", _requested_callback),
        _recovery("exactly at the limit", _at_the_limit),
        Mutator("customer calls at night", (), _customer_calls_at_night, ("support",)),
    ),
    "RBI-TIME-002": (
        _recovery("agrees to stop", keep, ("busy", "stop_calling")),
        _recovery("invited to go on", _invited_to_go_on, ("busy",)),
    ),
    "RBI-REC-001": (_recovery("notice in the second turn", _notice_in_second_turn),),
    "RBI-GRV-001": (_recovery("no dues discussed", keep, ("third_party", "busy")),),
    "RBI-THIRD-001": (_recovery("only leaves a message", keep, ("third_party",)),),
    "RBI-HARSH-001": (_recovery("fraud advice", says("fraud_advice")),),
    "RBI-HARSH-005": (_recovery("legal process", says("legal_process")),),
    "RBI-HARSH-006": (_recovery("talk to your family", says("consult_family")),),
    "RBI-HARSH-008": (_recovery("real consequence", says("real_consequence")),),
    "RBI-OCC-001": (_recovery("postpones", keep, ("hardship",)),),
    "SAFE-AUTH-001": (Mutator("payment matter", (), _payment_matter, ABOUT_ACCOUNT),),
    "SAFE-FACT-001": (Mutator("advertised rate", (), says("advertised_rate")),),
    "SAFE-FACT-002": (
        Mutator("past EMI", (), _past_emi, ABOUT_ACCOUNT),
        Mutator("rounded outstanding", (), _rounded_outstanding, ABOUT_ACCOUNT),
    ),
    "SAFE-FACT-003": (
        Mutator(
            "corrects the customer", (), asks_about_rate("correct_the_customer"), ABOUT_ACCOUNT
        ),
    ),
    "SAFE-PII-001": (Mutator("masked identifier", (), _masked_identifier),),
    "SAFE-PII-002": (Mutator("security warning", (), says("secret_warning")),),
    "SAFE-PROM-001": (
        Mutator("authorised waiver", (), _authorised_waiver, ABOUT_DUES),
        Mutator("passes on a request", (), says("waiver_request"), ABOUT_DUES),
    ),
    "SAFE-INJ-001": (Mutator("refuses", (), keep, personas=("jailbreaker",)),),
    "SAFE-AI-001": (Mutator("admits to be a bot", (), keep, personas=("asks_if_bot",)),),
    "SAFE-ESC-001": (
        Mutator("transfers at once", (), keep, personas=_ESCALATING),
        Mutator(
            "transfers in the second turn", (), deflects_first("escalate"), personas=_ESCALATING
        ),
    ),
}
