"""Batch audit, defined as a replay through the StreamingAuditor."""

from collections.abc import Mapping

from callguard.engine.streaming import StreamingAuditor
from callguard.policy.loader import PolicySet
from callguard.policy.registry import DETECTORS, Detector
from callguard.schema import CallRecord, Verdict
from callguard.semantic.model import SemanticModel


def audit_call(
    call: CallRecord,
    policy: PolicySet,
    detectors: Mapping[str, Detector] = DETECTORS,
    model: SemanticModel | None = None,
) -> Verdict:
    """Audit a finished call. Same code path as a live call, so both give the same verdict."""
    auditor = StreamingAuditor(call, policy, detectors, model)
    for turn in call.turns:
        auditor.on_turn(turn)
    return auditor.finalize()
