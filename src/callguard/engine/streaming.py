"""StreamingAuditor: findings turn by turn, verdict at call end."""

from collections.abc import Mapping
from time import perf_counter

from callguard import __version__
from callguard.detectors.common import AMBIGUOUS, DEGRADED, degraded
from callguard.engine.state import CallContext, CallState, Phase, TurnView, advance, apply_events
from callguard.engine.verdict import decide, sort_key
from callguard.policy.loader import PolicySet
from callguard.policy.registry import DETECTORS, ENGINE, Detector
from callguard.schema import CallRecord, Event, Finding, Turn, Verdict, VerdictLevel

NO_MODEL = "none"  # model_sha until the semantic tier exists


class StreamingAuditor:
    """Audits one call as its turns arrive.

    Invariants: a finding, once emitted, is never withdrawn; the verdict so far never goes down;
    nothing about later turns is known while a turn is judged. Duties that can be met until the end
    of the call, such as offering a grievance contact, are judged only in ``finalize``.
    """

    def __init__(
        self, call: CallRecord, policy: PolicySet, detectors: Mapping[str, Detector] = DETECTORS
    ) -> None:
        """Start a call from its metadata. Turns and labels in ``call`` are ignored."""
        self._call = call.model_copy(update={"turns": (), "labels": None, "expected_verdict": None})
        self._policy = policy
        self._detectors = detectors
        self._rules = policy.rules_for(call.call_date, call.campaign)
        self._events = list(call.events or ())
        self._state = CallState()
        self._findings: list[Finding] = []
        self._last_idx = -1
        self._verdict: Verdict | None = None
        started = perf_counter()
        opening = self._unavailable_detectors()
        if "turn_idx_renumbered" in call.warnings:
            # The order of turns is known but events and answers can no longer be placed reliably.
            opening.append(degraded(None, "turn indices were invalid"))
        self._record(opening + self._run(Phase.START))
        self._seconds = perf_counter() - started

    @property
    def state(self) -> CallState:
        """What has happened so far."""
        return self._state

    @property
    def findings(self) -> tuple[Finding, ...]:
        """Findings so far, in a reproducible order."""
        return tuple(sorted(self._findings, key=sort_key))

    @property
    def level(self) -> VerdictLevel:
        """Verdict so far."""
        return decide(self._findings, self._policy.thresholds, degraded=self._is_degraded)[0]

    def add_event(self, event: Event) -> None:
        """Add a platform event that arrives during the call."""
        self._events.append(event)
        self._call = self._call.model_copy(update={"events": (*(self._call.events or ()), event)})

    def on_turn(self, turn: Turn) -> list[Finding]:
        """Judge the next turn and return the new findings."""
        if self._verdict is not None:
            raise RuntimeError("the call is already finalized")
        if turn.idx <= self._last_idx:
            raise ValueError("turns must arrive with increasing idx")
        started = perf_counter()
        self._last_idx = turn.idx
        self._apply_events(turn.idx)
        loan = self._call.customer.loan if self._call.customer else None
        view = TurnView(turn, self._call.call_date, loan.loan_id if loan else None)
        new = self._record(self._run(Phase.TURN, view))
        self._state = advance(self._state, view, self._call, self._rules)
        self._seconds += perf_counter() - started
        return new

    def finalize(self) -> Verdict:
        """Judge the duties that were due by the end of the call and return the verdict."""
        if self._verdict is None:
            started = perf_counter()
            self._record(self._run(Phase.END))
            is_degraded = self._is_degraded
            level, score = decide(self._findings, self._policy.thresholds, degraded=is_degraded)
            self._seconds += perf_counter() - started
            self._verdict = Verdict(
                call_id=self._call.call_id,
                verdict=level,
                risk_score=score,
                findings=self.findings,
                policy_pack_sha=self._policy.sha256,
                model_sha=NO_MODEL,
                engine_version=__version__,
                degraded=is_degraded,
                timings_ms={"total": round(self._seconds * 1000, 3)},
            )
        return self._verdict

    @property
    def _is_degraded(self) -> bool:
        return any(finding.rule_id == DEGRADED for finding in self._findings)

    def _apply_events(self, turn_idx: int) -> None:
        """Apply events up to this turn in time order; one without a turn counts from the start."""
        due = [event for event in self._events if (event.at_turn or 0) <= turn_idx]
        self._events = [event for event in self._events if (event.at_turn or 0) > turn_idx]
        self._state = apply_events(self._state, sorted(due, key=lambda e: e.at_turn or 0))

    def _run(self, phase: Phase, view: TurnView | None = None) -> list[Finding]:
        """Run every check. A detector that fails degrades the call; it does not stop the audit."""
        context = CallContext(phase, self._call, self._call.call_date, self._state, view)
        findings = []
        for rule in self._rules:
            for check in rule.checks:
                detector = self._detectors.get(check.detector)
                if detector is None:
                    continue  # reported once, when the call started
                try:
                    findings += detector(context, rule, check.params)
                except Exception as error:
                    # Only the type: the message could quote what was said in the call.
                    kind = type(error).__name__
                    findings.append(degraded(view, "detector failed", rule=rule.id, error=kind))
        return findings

    def _unavailable_detectors(self) -> list[Finding]:
        """Report rules in force whose detector does not exist: they cannot be checked."""
        return [
            degraded(None, "detector not available", rule=rule.id, detector=check.detector)
            for rule in self._rules
            for check in rule.checks
            if check.detector != ENGINE and check.detector not in self._detectors
        ]

    def _record(self, findings: list[Finding]) -> list[Finding]:
        """Store the findings that are new and return them."""
        new: list[Finding] = []
        for candidate in findings:
            finding = self._complete(candidate)
            if not any(_is_same(finding, known) for known in (*self._findings, *new)):
                new.append(finding)
        self._findings += new
        rule_ids = frozenset(finding.rule_id for finding in new)
        self._state = self._state.with_reported(self._state.reported | rule_ids)
        return new

    def _complete(self, finding: Finding) -> Finding:
        """Give findings raised by the engine the severity and citation of their policy rule."""
        if finding.rule_id not in (DEGRADED, AMBIGUOUS):
            return finding
        rule = self._policy.rule(finding.rule_id)
        return finding.model_copy(update={"severity": rule.severity, "citation": rule.citation})


def _is_same(finding: Finding, known: Finding) -> bool:
    """Return whether a finding repeats a known one.

    A check that is impossible for lack of data stays impossible: one report per reason is enough.
    """
    if finding.rule_id == known.rule_id == DEGRADED:
        return finding.details == known.details
    return finding == known
