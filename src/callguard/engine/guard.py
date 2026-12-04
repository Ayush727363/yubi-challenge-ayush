"""Pre-TTS check of the agent's proposed next utterance."""

from time import perf_counter

from callguard.detectors.common import DEGRADED
from callguard.engine.streaming import StreamingAuditor
from callguard.engine.verdict import decide
from callguard.schema import GuardAction, GuardDecision, VerdictLevel

_ACTIONS = {
    VerdictLevel.PASS: GuardAction.ALLOW,
    VerdictLevel.REVIEW: GuardAction.REVIEW,
    VerdictLevel.BLOCK: GuardAction.BLOCK,
}


def check_proposed_utterance(auditor: StreamingAuditor, text: str) -> GuardDecision:
    """Decide whether the agent may say ``text`` next.

    Uses the detectors and the verdict function of the audit on this utterance alone: an earlier
    violation does not block a harmless sentence. The auditor is not changed. If the agent speaks,
    pass the turn to ``on_turn``.
    """
    started = perf_counter()
    findings = auditor.preview(text)
    is_degraded = any(finding.rule_id == DEGRADED for finding in findings)
    level, _ = decide(findings, auditor.policy.thresholds, degraded=is_degraded)
    reasons = [
        f"{finding.rule_id}: {auditor.policy.rule(finding.rule_id).title} ({finding.citation})"
        for finding in findings
    ]
    return GuardDecision(
        action=_ACTIONS[level],
        reasons=tuple(dict.fromkeys(reasons)),
        findings=findings,
        policy_pack_sha=auditor.policy.sha256,
        model_sha=auditor.model_sha,
        latency_ms=round((perf_counter() - started) * 1000, 3),
    )
