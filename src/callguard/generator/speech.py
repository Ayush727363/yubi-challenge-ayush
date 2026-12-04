"""How people say and write numbers, dates and identifiers.

Written from scratch on purpose. If it shared tables with ``callguard.normalize``, a wrong Hindi
word would be produced and understood wrongly in the same way, and no test would notice.
"""

from collections.abc import Callable
from datetime import date
from random import Random

_ENGLISH = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen"
).split()
_ENGLISH_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_HINDI = (
    "shunya ek do teen chaar paanch chhe saat aath nau das "
    "gyarah barah terah chaudah pandrah solah satrah atharah unnis bees "
    "ikkis bais teis chaubis pachis chhabbis sattais atthais untis tees "
    "ikattis battis taintis chauntis paintis chhattis saintis adtis untalis chalis "
    "iktalis bayalis taintalis chavalis paintalis chhiyalis saintalis adtalis unchas pachas "
    "ikyavan bavan tirpan chauvan pachpan chhappan sattavan atthavan unsath saath "
    "iksath basath tirsath chaunsath painsath chhiyasath sarsath adsath unhattar sattar "
    "ikhattar bahattar tihattar chauhattar pachhattar chhihattar satahattar athhattar unyasi assi "
    "ikyasi bayasi tirasi chaurasi pachasi chhiyasi sattasi atthasi navasi nabbe "
    "ikyanve banve tiranve chauranve pachanve chhiyanve sattanve atthanve ninyanve"
).split()
_MONTHS = (
    "January February March April May June July August September October November December"
).split()
_ORDINALS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
    "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
).split()


def in_english(n: int) -> str:
    """Write a whole number in Indian English words."""
    for size, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = f" {in_english(n % size)}" if n % size else ""
            return f"{in_english(n // size)} {name}{rest}"
    if n >= 20:
        return _ENGLISH_TENS[n // 10 - 2] + (f" {_ENGLISH[n % 10]}" if n % 10 else "")
    return _ENGLISH[n]


def in_hindi(n: int) -> str:
    """Write a whole number in romanized Hindi words."""
    for size, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "hazaar"), (100, "sau")):
        if n >= size:
            rest = f" {in_hindi(n % size)}" if n % size else ""
            return f"{in_hindi(n // size)} {name}{rest}"
    return _HINDI[n]


def grouped(n: int) -> str:
    """Write digits with Indian grouping: 245000 is 2,45,000."""
    head, tail = str(n)[:-3], str(n)[-3:]
    parts: list[str] = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*parts, tail])


def say_money(amount: int, language: str, random: Random) -> str:
    """Say an amount of rupees, with or without the currency."""
    spoken = in_hindi(amount) if language == "hi" else in_english(amount)
    currency = "rupees" if language == "en" else "rupaye"
    styles = [
        f"₹{grouped(amount)}",
        f"Rs {grouped(amount)}",
        f"Rs. {grouped(amount)}/-",
        f"{grouped(amount)} {currency}",
        f"{grouped(amount)}",
        f"{amount} {currency}",
        f"{amount}",
        f"{spoken} {currency}",
        f"{spoken} {currency}",
    ]
    return random.choice(styles)


def say_rate(rate: float, language: str, random: Random) -> str:
    """Say a yearly percentage. Rates are multiples of a quarter."""
    whole, part = int(rate), rate - int(rate)
    percent = random.choice(
        ["percent", "%", "per cent"] + (["pratishat"] * 2 if language == "hi" else [])
    )
    digits = f"{rate:g}" + ("%" if percent == "%" else f" {percent}")
    if percent == "%":
        percent = "percent"
    english = in_english(whole)
    if part:
        english += " point " + " ".join(_ENGLISH[int(d)] for d in f"{part:g}"[2:])
    hindi = in_hindi(whole)
    if part == 0.5:
        hindi = f"saade {hindi}"
    elif part == 0.25:
        hindi = f"sava {hindi}"
    elif part == 0.75:
        hindi = f"paune {in_hindi(whole + 1)}"
    return random.choice([digits, digits, f"{hindi if language == 'hi' else english} {percent}"])


def say_date(day: date, language: str, random: Random, *, near: bool = False) -> str:
    """Say a date without its year. ``near`` allows "10 tareekh", which is clear only nearby."""
    month = _MONTHS[day.month - 1]
    styles = [f"{day.day} {month}", f"{_th(day.day)} {month}", f"{month} {day.day}"]
    if language == "en":
        styles.append(f"the {_ordinal(day.day)} of {month}")
    else:
        styles += [f"{in_hindi(day.day)} {month}", f"{day.day} {month}"]
        if near:
            styles += [f"{day.day} tareekh", f"{in_hindi(day.day)} tareekh"]
    styles.append(f"{day.day:02}/{day.month:02}")
    return random.choice(styles)


def say_birth_date(day: date, language: str, random: Random) -> str:
    """Say a date of birth with its year."""
    month = _MONTHS[day.month - 1]
    century, rest = divmod(day.year, 100)
    english_year = (
        f"{in_english(century)} {in_english(rest)}" if century == 19 else in_english(day.year)
    )
    hindi_year = f"unnis sau {in_hindi(rest)}" if century == 19 else in_hindi(day.year)
    styles = [
        f"{day.day} {month} {day.year}",
        f"{_th(day.day)} {month} {day.year}",
        f"{day.day:02}/{day.month:02}/{day.year}",
        f"{in_hindi(day.day)} {month} {hindi_year}"
        if language == "hi"
        else f"{_ordinal(day.day)} {month} {english_year}",
    ]
    return random.choice(styles)


def say_digits(digits: str, language: str, random: Random) -> str:
    """Say a short code such as 4821, digit by digit or as written."""
    words = _HINDI if language == "hi" else _ENGLISH
    styles = [digits, digits, " ".join(digits), " ".join(words[int(d)] for d in digits)]
    return random.choice(styles)


def say_identifier(value: str, random: Random) -> str:
    """Write an identifier plain, in groups of four, spaced out or in words."""
    if not value.isdigit():
        return random.choice([value, value, " ".join(value)])
    groups = " ".join(value[i : i + 4] for i in range(0, len(value), 4))
    return random.choice([value, groups, groups, " ".join(_ENGLISH[int(d)] for d in value)])


def check_digit(payload: str, is_valid: Callable[[str], bool]) -> str:
    """Return the payload completed by the check digit that makes it valid."""
    return next(payload + digit for digit in "0123456789" if is_valid(payload + digit))


def verhoeff(digits: str) -> bool:
    """Return whether the Verhoeff checksum holds, computed in the dihedral group itself."""
    base, check = (1, 5, 7, 6, 2, 8, 3, 0, 9, 4), 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        for _ in range(position % 8):
            value = base[value]
        if check < 5:
            check = (check + value) % 5 + (5 if value >= 5 else 0)
        else:
            check = (check - value) % 5 + (0 if value >= 5 else 5)
    return check == 0


def luhn(digits: str) -> bool:
    """Return whether the Luhn checksum holds."""
    doubled = (c if i % 2 == 0 else str(2 * int(c)) for i, c in enumerate(reversed(digits)))
    return sum(int(c) for c in "".join(doubled)) % 10 == 0


def _th(day: int) -> str:
    suffix = "th" if 10 <= day % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def _ordinal(day: int) -> str:
    if day <= 20:
        return _ORDINALS[day - 1]
    if day == 30:
        return "thirtieth"
    return f"{'twenty' if day < 30 else 'thirty'} {_ORDINALS[day % 10 - 1]}"
