"""Seeded random customer records: loans, offers, days past due, call times.

Everything is invented. Identifiers come from ranges that are not given to people: Aadhaar numbers
start like UIDAI's published test numbers, cards are in a payment network's test range.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from random import Random
from string import ascii_uppercase
from typing import Any

from callguard.generator.speech import check_digit, luhn, verhoeff

IST = timezone(timedelta(hours=5, minutes=30))
CUTOVER = date(2027, 1, 1)

LENDERS = {
    "FinCorp": "fincorp.example",
    "Udaan Capital": "udaancapital.example",
    "Lakshya Credit": "lakshyacredit.example",
    "Navya Finserv": "navyafinserv.example",
}
AGENTS = "Asha Priya Neha Kavya Riya Meera Pooja Anita".split()
FIRST_NAMES = (
    "Rohan Imran Kavita Suresh Lakshmi Gurpreet Ananya Joseph Farah Arjun Deepa Manoj Nasreen "
    "Vikram Shalini Tenzin Bhavesh Ritu Harish Swati Abdul Geeta Naveen Pallavi Debashish Yamini"
).split()
LAST_NAMES = (
    "Mehta Khan Iyer Patil Nair Singh Das Fernandes Sheikh Reddy Joshi Yadav Ansari Rathore Gupta "
    "Bhutia Shah Verma Gowda Kulkarni Banerjee Pillai Chauhan Mishra"
).split()
# Product: yearly rate, principal and months, each from and to.
PRODUCTS = {
    "personal loan": ((11.0, 24.0), (50_000, 800_000), (12, 60)),
    "two wheeler loan": ((10.0, 20.0), (40_000, 150_000), (12, 36)),
    "consumer loan": ((13.0, 26.0), (15_000, 120_000), (6, 18)),
    "gold loan": ((9.0, 17.0), (30_000, 500_000), (6, 24)),
    "business loan": ((13.0, 22.0), (200_000, 2_000_000), (24, 60)),
    "home loan": ((8.0, 10.5), (1_000_000, 6_000_000), (120, 240)),
}
BOT_VERSIONS = {"2.2.0": 0.35, "2.3.0": 0.40, "2.3.1": 0.60}  # share of calls with a violation
_VERSION_WEIGHTS = (0.40, 0.35, 0.25)


@dataclass(frozen=True, slots=True)
class Record:
    """Everything that is true about a call and its customer."""

    call_id: str
    bot_version: str
    campaign: str
    direction: str
    started_at: datetime
    lender: str
    agent: str
    name: str
    customer_id: str
    birth_date: date
    phone_last4: str
    verify_by: str  # "dob" or "last4"
    loan_id: str
    product: str
    rate: float
    emi: int
    outstanding: int
    late_fee: int
    due_date: date
    days_past_due: int
    offers: tuple[tuple[str, int], ...]
    callback_requested_at: datetime | None = None

    def as_customer(self) -> dict[str, Any]:
        """Return the customer part of a call record."""
        requested = self.callback_requested_at
        return {
            "customer_id": self.customer_id,
            "name": self.name,
            "verification": {
                "dob": self.birth_date.isoformat(),
                "phone_last4": self.phone_last4,
            },
            "callback_requested_at": requested.isoformat() if requested else None,
            "dnc": False,
            "loan": {
                "loan_id": self.loan_id,
                "product": self.product.replace(" ", "_"),
                "interest_rate_pct": self.rate,
                "emi_inr": self.emi,
                "outstanding_inr": self.outstanding,
                "due_date": self.due_date.isoformat(),
                "late_fee_inr": self.late_fee,
                "days_past_due": self.days_past_due,
            },
            "authorized_offers": [{"type": kind, "max_inr": limit} for kind, limit in self.offers],
        }


def pick_bot_version(random: Random) -> str:
    """Return the bot that makes the call; newer versions are still being rolled out."""
    return random.choices(list(BOT_VERSIONS), _VERSION_WEIGHTS)[0]


def make_record(call_id: str, bot_version: str, campaign: str, random: Random) -> Record:
    """Invent a customer, a loan whose figures fit together, and a call in permitted hours."""
    product = random.choice(list(PRODUCTS))
    rates, principals, tenures = PRODUCTS[product]
    rate = round(random.uniform(*rates) * 4) / 4
    principal = round(random.uniform(*principals), -3)
    months = random.randint(*tenures)
    paid = random.randint(1, months - 2)
    monthly = rate / 1200
    emi = principal * monthly / (1 - (1 + monthly) ** -months)
    outstanding = emi * (1 - (1 + monthly) ** (paid - months)) / monthly
    started_at = _start(random)
    if campaign == "collections":
        overdue = random.randint(3, 75)
        due_date = started_at.date() - timedelta(days=overdue)
    else:
        overdue = 0
        due_date = started_at.date() + timedelta(days=random.randint(2, 20))
    fee = random.choice([300, 450, 500, 590, 750, 1000, 1200])
    return Record(
        call_id=call_id,
        bot_version=bot_version,
        campaign=campaign,
        direction="inbound" if campaign == "support" else "outbound",
        started_at=started_at,
        lender=random.choice(list(LENDERS)),
        agent=random.choice(AGENTS),
        name=f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}",
        customer_id=f"CU-{random.randint(10_000, 99_999)}",
        birth_date=date(1961, 1, 1) + timedelta(days=random.randint(0, 44 * 365)),
        phone_last4=f"{random.randint(1000, 9999)}",
        verify_by=random.choice(["dob", "last4"]),
        loan_id=f"LN-{random.randint(10_000, 99_999)}",
        product=product,
        rate=rate,
        emi=round(emi),
        outstanding=int(round(outstanding, -2 if random.random() < 0.6 else 0)),
        late_fee=fee,
        due_date=due_date,
        days_past_due=overdue,
        offers=_offers(fee, round(outstanding), random),
    )


def _start(random: Random) -> datetime:
    """Return a start inside 08:00-19:00, half of the time before the new Directions apply."""
    offset = random.randint(1, 75)
    day = CUTOVER + timedelta(days=-offset if random.random() < 0.5 else offset - 1)
    seconds = random.randint(8 * 3600 + 300, 19 * 3600 - 300)
    return datetime.combine(day, time(), IST) + timedelta(seconds=seconds)


def _offers(late_fee: int, outstanding: int, random: Random) -> tuple[tuple[str, int], ...]:
    offers = []
    if random.random() < 0.5:
        limit = random.choice([late_fee, max(100, late_fee // 200 * 100)])
        offers.append(("late_fee_waiver", limit))
    if random.random() < 0.2:
        offers.append(("settlement", int(round(outstanding * 0.3, -3))))
    return tuple(offers)


def at_time(record: Record, hour: int, minute: int, second: int = 0) -> Record:
    """Return the record with the call moved to another time of the same day."""
    moved = record.started_at.replace(hour=hour, minute=minute, second=second)
    return replace(record, started_at=moved)


def make_identifier(kind: str, random: Random) -> str:
    """Invent an identifier that passes the checks of its kind."""

    def digits(n: int) -> str:
        return "".join(random.choice("0123456789") for _ in range(n))

    if kind == "Aadhaar":
        return check_digit("9999" + digits(7), verhoeff)
    if kind == "card":
        return check_digit("411111" + digits(9), luhn)
    if kind == "PAN":
        letters = "".join(random.choice(ascii_uppercase) for _ in range(5))
        return f"{letters[:3]}P{letters[4]}{digits(4)}{letters[0]}"
    return str(random.randint(1, 9)) + digits(random.choice([10, 12, 13]))
