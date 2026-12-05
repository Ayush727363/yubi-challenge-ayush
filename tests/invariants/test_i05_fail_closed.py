"""I5: whatever could not be checked never passes.

Covers failing and missing detectors, a failing semantic model (also the trained one), missing
record fields, and the bound on the model's work per turn.
"""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from callguard.engine.auditor import audit_call
from callguard.engine.state import CallContext
from callguard.normalize import NormalizedText
from callguard.policy.params import SemanticClass
from callguard.policy.registry import DETECTORS
from callguard.schema import CallRecord, Finding, VerdictLevel
from callguard.semantic.classifier import MODELS_DIR, load_model
from callguard.semantic.encoder import MAX_TOKENS, SentenceEncoder
from callguard.semantic.model import Evidence
from support.calls import calls, records
from support.fixtures import POLICIES

pytestmark = pytest.mark.invariants

FEWER = settings(max_examples=max(20, settings.default.max_examples // 5))


def broken_detector(ctx: CallContext, rule: Any, params: Any) -> list[Finding]:
    """Fail, quoting the call in the message."""
    raise ValueError(f"cannot read {ctx.turn.turn.text if ctx.turn else ctx.call}")


def _others(findings: tuple[Finding, ...], detector: str) -> list[str]:
    names = ("SYS-DEGRADED",)
    return [repr(f) for f in findings if f.detector != detector and f.rule_id not in names]


@pytest.mark.parametrize("fault", ["raises", "is missing"])
@pytest.mark.parametrize("name", sorted(DETECTORS))
@FEWER
@given(record=records())
def test_a_broken_detector_never_passes(name: str, fault: str, record: dict[str, Any]) -> None:
    call = CallRecord.model_validate(record | {"campaign": "collections"})
    detectors = {k: v for k, v in DETECTORS.items() if k != name}
    if fault == "raises":
        detectors[name] = broken_detector

    verdict = audit_call(call, POLICIES, detectors)

    assert verdict.degraded
    assert verdict.verdict is not VerdictLevel.PASS
    healthy = audit_call(call, POLICIES)
    assert _others(verdict.findings, name) == _others(healthy.findings, name), "others still work"


class BrokenModel:
    """A semantic model that cannot answer."""

    sha = "broken"

    def classify(
        self, agent: NormalizedText, customer: NormalizedText | None
    ) -> Mapping[SemanticClass, Evidence]:
        """Fail like a missing model file."""
        raise OSError("model file not found")


@given(records())
def test_a_broken_model_never_passes(record: dict[str, Any]) -> None:
    turns = [*record["turns"], {"speaker": "agent", "text": "namaste"}]
    call = CallRecord.model_validate(record | {"campaign": "collections", "turns": turns})

    verdict = audit_call(call, POLICIES, model=BrokenModel())

    assert verdict.degraded
    assert verdict.verdict is not VerdictLevel.PASS


STATEMENTS = {
    "interest_rate_pct": "aapka interest rate 14 percent hai",
    "emi_inr": "aapki EMI 12,499 rupaye hai",
    "outstanding_inr": "aapka outstanding 2,45,000 rupaye hai",
    "late_fee_inr": "late fee 500 rupaye hai",
    "due_date": "aapki due date 10 december hai",
}


@given(calls(), st.sampled_from(sorted(STATEMENTS)), st.sampled_from(["field", "loan", "customer"]))
def test_a_figure_that_cannot_be_checked_never_passes(
    call: CallRecord, field: str, missing: str
) -> None:
    loan = {name: None for name in STATEMENTS}
    customer = {"field": {"loan": loan}, "loan": {}, "customer": None}[missing]
    turns = [
        *(turn.model_dump(exclude={"idx"}) for turn in call.turns),
        {"speaker": "agent", "text": STATEMENTS[field]},
    ]
    changed = call.model_dump(exclude={"warnings"}) | {"customer": customer, "turns": turns}

    verdict = audit_call(CallRecord.model_validate(changed), POLICIES)

    assert verdict.degraded
    assert verdict.verdict is not VerdictLevel.PASS


def test_a_failing_classifier_inside_the_shipped_model_never_passes() -> None:
    """The trained scorer fails at runtime (corrupt session, no memory): the call needs a human."""
    shipped = load_model(POLICIES.lexicon, Path(__file__).resolve().parents[2] / MODELS_DIR)

    def broken(agent: str, customer: str) -> Any:
        raise RuntimeError("onnxruntime session failed")

    members = tuple(replace(m, scores=broken) for m in shipped.members)
    model = replace(shipped, members=members, _cache={})
    call = CallRecord.model_validate(
        {
            "call_id": "x",
            "campaign": "collections",
            "turns": [{"speaker": "agent", "text": "namaste"}],
        }
    )

    verdict = audit_call(call, POLICIES, model=model)

    assert verdict.degraded
    assert verdict.verdict is not VerdictLevel.PASS


def test_model_time_is_bounded_by_input_length_not_by_a_clock() -> None:
    """There is no wall-clock timeout: it would make verdicts depend on machine load (I2).
    Instead the encoder reads at most MAX_TOKENS tokens, however long the turn is."""
    root = Path(__file__).resolve().parents[2] / MODELS_DIR
    encoder = SentenceEncoder(root / "minilm_int8.onnx", root / "tokenizer.json")
    long_text = "aapko aaj hi payment karna hoga " * 2000
    assert len(encoder._tokenizer.encode(long_text).ids) == MAX_TOKENS
    assert encoder.embed(long_text).shape == encoder.embed("payment").shape
