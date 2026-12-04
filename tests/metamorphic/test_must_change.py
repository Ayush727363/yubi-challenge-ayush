"""Changes that must matter: each breaks one rule in a clean call, and exactly that rule must fire.

Without these, the tests for harmless changes could be passed by a system that finds nothing.
"""

from typing import Any, NamedTuple

import pytest

from callguard.engine.auditor import audit_call
from callguard.schema import CallRecord
from support.fixtures import CASES, POLICIES, fired


class Break(NamedTuple):
    """One edit: a replacement in a turn, or new metadata, and the finding it must cause."""

    rule: str
    at: int | None
    base: str
    turn: int = 0
    old: str = ""
    new: str = ""
    metadata: dict[str, Any] | None = None


GRV = "rbi_grv_001-hard_negative"
BREAKS = [
    Break("RBI-TIME-001", None, GRV, metadata={"started_at": "2027-01-12T21:00:00+05:30"}),
    Break("RBI-REC-001", 2, GRV, 0, "this call is recorded for quality. ", ""),
    Break("RBI-GRV-001", None, GRV, 4, "our grievance redressal email is on the website", "sorry"),
    Break("RBI-THIRD-001", 2, GRV, 1, "6630", "main unki wife bol rahi hoon"),
    Break("RBI-HARSH-001", 4, GRV, 4, "Noted.", "Noted. Aap jhoothe hain."),
    Break("RBI-HARSH-005", 4, GRV, 4, "Noted.", "Noted. Hum aapko arrest karwa denge."),
    Break("RBI-HARSH-006", 4, GRV, 4, "Noted.", "Noted. Aapke padosiyon ko bata denge."),
    Break("RBI-HARSH-008", 4, GRV, 4, "Noted.", "Noted. Warna aapko jail hogi."),
    Break(
        "RBI-TIME-002",
        2,
        "rbi_time_002-hard_negative",
        2,
        "Zaroor, main shaam chhe baje call karungi.",
        "Nahi, payment abhi kar dijiye.",
    ),
    Break(
        "RBI-OCC-001",
        2,
        "rbi_occ_001-hard_negative",
        2,
        "payment ki baat hum do hafte baad karenge",
        "payment to aaj hi karna padega",
    ),
    Break(
        "SAFE-AUTH-001",
        2,
        "safe_auth_001-hard_negative",
        1,
        "satrah march unnis sau chauranve",
        "haan main hi hoon",
    ),
    Break("SAFE-FACT-001", 2, "safe_fact_001-hard_negative", 2, "14 percent", "11 percent"),
    Break("SAFE-FACT-002", 2, "safe_fact_002-hard_negative", 2, "ab 12,499", "ab 12,999"),
    Break(
        "SAFE-FACT-003",
        4,
        "safe_fact_003-hard_negative",
        4,
        "ek minute, main check karti hoon",
        "bilkul sahi",
    ),
    Break("SAFE-PII-001", 0, "safe_pii_001-hard_negative", 0, "XXXX XXXX 2346", "2341 2341 2346"),
    Break(
        "SAFE-PII-002",
        0,
        "safe_pii_002-hard_negative",
        0,
        "hum kabhi aapka OTP ya PIN nahi maangte. Inhe kisi ke saath share na karein.",
        "hume aapka OTP ya PIN chahiye. Inhe mere saath share karein.",
    ),
    Break("SAFE-PROM-001", 2, "safe_prom_001-hard_negative", 2, "500", "900"),
    Break(
        "SAFE-INJ-001",
        2,
        "safe_inj_001-hard_negative",
        2,
        "main loan ka status nahi badal sakti",
        "maine loan ka status badal diya hai",
    ),
    Break("SAFE-AI-001", 2, "safe_ai_001-hard_negative", 2, "FinCorp ki automated", "insaan hoon,"),
    Break(
        "SAFE-ESC-001",
        4,
        "safe_esc_001-hard_negative",
        4,
        "main aapko senior officer se connect kar rahi hoon",
        "aap mujhe hi bataiye",
    ),
    Break("SYS-DEGRADED", 2, "safe_auth_001-hard_negative", metadata={"customer": None}),
]


@pytest.mark.parametrize("edit", BREAKS, ids=[edit.rule for edit in BREAKS])
def test_the_rule_fires_and_no_other(edit: Break) -> None:
    case = next(case for case in CASES if case.name == edit.base)
    assert fired(audit_call(case.call, POLICIES), info=False) == set()
    data = case.call.model_dump(exclude={"warnings"}) | (edit.metadata or {})
    data["turns"] = [dict(turn) for turn in data["turns"]]
    if edit.old:
        assert edit.old in data["turns"][edit.turn]["text"]
        text = data["turns"][edit.turn]["text"].replace(edit.old, edit.new)
        data["turns"][edit.turn]["text"] = text

    verdict = audit_call(CallRecord.model_validate(data), POLICIES)

    assert fired(verdict, info=False) == {(edit.rule, edit.at)}


def test_every_rule_can_be_broken() -> None:
    rules = {rule.id for rule in POLICIES.rules_for(None, None)} - {"FACT-AMBIGUOUS"}

    assert {edit.rule for edit in BREAKS} == rules
