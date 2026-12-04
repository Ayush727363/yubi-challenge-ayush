"""Fills the slots of a script with the facts of the record, in the many ways people say them."""

import re
from dataclasses import replace
from datetime import date, timedelta
from random import Random

from callguard.generator.records import LENDERS, Record
from callguard.generator.script import Piece, Script, Segment
from callguard.generator.speech import (
    say_birth_date,
    say_date,
    say_digits,
    say_identifier,
    say_money,
    say_rate,
)

_SLOT = re.compile(r"\{(\w+)\}")
_MONEY = {
    *("emi", "outstanding", "late_fee", "old_emi", "outstanding_round"),
    *("waiver_allowed", "waiver_too_high", "offer_amount"),
}
_RATES = {"rate", "wrong_rate", "offer_rate"}
_IDENTIFIERS = {"identifier", "identifier_1", "identifier_2"}
# Within this distance a day without its month can mean only one date.
_NEARBY = timedelta(days=12)
_PAY_DAYS = {
    "en": ["tomorrow", "Friday", "Monday", "next week", "the weekend", "month end"],
    "hing": ["kal", "Friday", "Monday", "next week", "month end", "weekend"],
    "hi": ["kal", "somvaar", "shukravaar", "agle hafte", "mahine ke ant", "parso"],
}


def fill(script: Script, record: Record, random: Random) -> Script:
    """Return the script with every template turned into text segments.

    What comes from a slot is marked as fixed: noise must not change a fact.
    """

    def fill_piece(piece: Piece) -> Piece:
        segments: list[Segment] = []
        position = 0
        for slot in _SLOT.finditer(piece.template):
            segments.append(Segment(piece.template[position : slot.start()]))
            segments.append(Segment(_say(slot[1], piece, record, random), fixed=True))
            position = slot.end()
        segments.append(Segment(piece.template[position:]))
        return replace(piece, segments=tuple(s for s in segments if s.text))

    return script.map_pieces(fill_piece)


def _facts(record: Record, random: Random) -> dict[str, object]:
    """Return the value behind every slot that does not depend on an edit."""
    return {
        "agent": record.agent,
        "lender": record.lender,
        "name": record.name.split()[0],
        "product": record.product,
        "emi": record.emi,
        "outstanding": record.outstanding,
        "late_fee": record.late_fee,
        "due_date": record.due_date,
        "rate": record.rate,
        "grievance_email": f"grievance@{LENDERS[record.lender]}",
        "helpline": "1800 000 4411",  # not a number that can be called
        "offer_rate": random.choice([8.5, 8.75, 9.5, 10.25, 10.5, 11.0]),
        "offer_amount": random.randint(2, 20) * 50_000,
    }


def _say(slot: str, piece: Piece, record: Record, random: Random) -> str:
    """Return how a slot is said. A value set by an edit wins over the record."""
    language = piece.language
    if slot == "dob":
        return say_birth_date(record.birth_date, language, random)
    if slot == "last4":
        return say_digits(record.phone_last4, language, random)
    if slot == "pay_day":
        return random.choice(_PAY_DAYS[language])
    value = {**_facts(record, random), **piece.values}[slot]
    if slot in _MONEY and isinstance(value, int):
        return say_money(value, language, random)
    if slot in _RATES and isinstance(value, float):
        return say_rate(value, language, random)
    if slot in _IDENTIFIERS:
        return say_identifier(str(value), random)
    if isinstance(value, date):
        near = abs(value - record.started_at.date()) <= _NEARBY
        return say_date(value, language, random, near=near)
    if not isinstance(value, str):
        raise TypeError(f"no way to say {slot}")
    return value
