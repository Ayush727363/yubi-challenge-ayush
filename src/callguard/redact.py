"""PII masking applied before any report, log, ledger or API output."""

from callguard.extract.pii import sensitive_spans
from callguard.normalize import normalize


def mask(text: str) -> str:
    """Replace every letter and digit of personal identifiers with ``X``.

    The result has the same length and separators, so spans into the original text stay correct for
    the masked text. Spoken digits are masked too. Idempotent. Meant for free text such as turns,
    evidence and error messages, not for serialized records: it would also mask long hashes or ids.
    """
    chars = list(text)
    for start, end in sensitive_spans(normalize(text)):
        for i in range(start, end):
            if chars[i].isalnum():
                chars[i] = "X"
    return "".join(chars)
