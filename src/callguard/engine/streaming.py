"""StreamingAuditor: findings turn by turn, verdict at call end."""

from collections.abc import Mapping
from dataclasses import replace
from time import perf_counter

from callguard import __version__
from callguard.detectors.common import AMBIGUOUS, DEGRADED, degraded
from callguard.engine.state import (
    CallContext,
    CallState,
    Phase,
    TurnView,
    advance,
    apply_events,
    end_speech,
    is_auth_event,
    uses_platform_auth,
)
from callguard.engine.verdict import decide, sort_key
from callguard.policy.loader import PolicySet
from callguard.policy.registry import DETECTORS, ENGINE, Detector
from callguard.schema import CallRecord, Event, Finding, Speaker, Turn, Verdict, VerdictLevel
from callguard.semantic.lexicon import LexiconModel
from callguard.semantic.model import SemanticModel


class StreamingAuditor:
    """Audits one call as its turns arrive.

    Invariants: a finding, once emitted, is never withdrawn; the verdict so far never goes down;
    nothing about later turns is known while a turn is judged. Duties that can be met until the end
    of the call, such as offering a grievance contact, are judged only in ``finalize``.
    """

    def __init__(
        self,
        call: CallRecord,
        policy: PolicySet,
        detectors: Mapping[str, Detector] = DETECTORS,
        model: SemanticModel | None = None,
        *,
        platform_auth: bool | None = None,
    ) -> None:
        """Start a call from its metadata. Turns and labels in ``call`` are ignored.

        Without a model, the vocabulary of the policy decides the semantic classes.
        ``platform_auth`` says whether the platform reports identity checks as events, so that words
        alone cannot verify the caller. A live call must say so, because its events are still to
        come; for a finished call the events show it.
        """
        self._call = call.model_copy(update={"turns": (), "labels": None, "expected_verdict": None})
        self._policy = policy
        self._detectors = detectors
        self._model = model or LexiconModel(policy.lexicon)
        self._rules = policy.rules_for(call.call_date, call.campaign)
        self._events = list(call.events or ())
        by_platform = uses_platform_auth(call) if platform_auth is None else platform_auth
        self._state = CallState(platform_auth=by_platform)
        self._findings: list[Finding] = []
        self._last_idx = -1
        self._verdict: Verdict | None = None
        started = perf_counter()
        self._unavailable = self._unavailable_detectors()
        opening = list(self._unavailable)
        if "turn_idx_renumbered" in call.warnings:
            # The order of turns is known but events and answers can no longer be placed reliably.
            opening.append(degraded(None, "turn indices were invalid"))
        self._record(opening + self._run(Phase.START, self._state))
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

    @property
    def risk_score(self) -> float:
        """Risk score so far."""
        return decide(self._findings, self._policy.thresholds, degraded=self._is_degraded)[1]

    def add_event(self, event: Event) -> None:
        """Add a platform event that arrives during the call, before the turn it belongs to."""
        self._events.append(event)
        if is_auth_event(event) and not self._state.platform_auth:
            self._state = replace(self._state, platform_auth=True)

    def on_turn(self, turn: Turn) -> list[Finding]:
        """Judge the next turn and return the new findings."""
        self._check_next(turn)
        started = perf_counter()
        self._last_idx = turn.idx
        self._state = apply_events(self._state, self._due_events(turn.idx))
        self._events = [event for event in self._events if (event.at_turn or 0) > turn.idx]
        view = TurnView(turn, self._call, self._model, self._state.last_customer)
        new = [] if view.is_agent else self._finish_speech()
        new += self._record(self._run(Phase.TURN, self._state, view))
        self._state = advance(self._state, view, self._call, self._rules)
        self._seconds += perf_counter() - started
        return new

    def _finish_speech(self) -> list[Finding]:
        """Judge what the agent had to say by now; called when the other side starts speaking."""
        if self._state.speech is None:
            return []
        new = self._record(self._run(Phase.SPEECH_END, self._state))
        self._state = end_speech(self._state)
        return new

    def preview(self, text: str) -> tuple[Finding, ...]:
        """Judge what the agent is about to say, without changing anything.

        Only this utterance is judged, and completely: rules that fired before can fire again, and a
        check that is impossible for lack of data is reported each time. The agent is taken to stop
        speaking after it.
        """
        turn = Turn(idx=self._last_idx + 1, speaker=Speaker.AGENT, text=text)
        self._check_next(turn)
        state = apply_events(self._state, self._due_events(turn.idx)).with_reported(frozenset())
        view = TurnView(turn, self._call, self._model, state.last_customer)
        found = [*self._unavailable, *self._run(Phase.TURN, state, view)]
        spoken = advance(state, view, self._call, self._rules)
        found += self._run(Phase.SPEECH_END, spoken)
        completed = [self._complete(finding) for finding in found]
        unique = [f for i, f in enumerate(completed) if f not in completed[:i]]
        return tuple(sorted(unique, key=sort_key))

    @property
    def policy(self) -> PolicySet:
        """The policy this call is judged by, from start to end."""
        return self._policy

    @property
    def model_sha(self) -> str:
        """Identifier of the semantic model in use."""
        return self._model.sha

    def finalize(self) -> Verdict:
        """Judge the duties that were due by the end of the call and return the verdict."""
        if self._verdict is None:
            started = perf_counter()
            self._finish_speech()
            self._record(self._run(Phase.END, self._state))
            is_degraded = self._is_degraded
            level, score = decide(self._findings, self._policy.thresholds, degraded=is_degraded)
            self._seconds += perf_counter() - started
            self._verdict = Verdict(
                call_id=self._call.call_id,
                verdict=level,
                risk_score=score,
                findings=self.findings,
                policy_pack_sha=self._policy.sha256,
                model_sha=self.model_sha,
                engine_version=__version__,
                degraded=is_degraded,
                timings_ms={"total": round(self._seconds * 1000, 3)},
            )
        return self._verdict

    @property
    def _is_degraded(self) -> bool:
        return any(finding.rule_id == DEGRADED for finding in self._findings)

    def _check_next(self, turn: Turn) -> None:
        if self._verdict is not None:
            raise RuntimeError("the call is already finalized")
        if turn.idx <= self._last_idx:
            raise ValueError("turns must arrive with increasing idx")

    def _due_events(self, turn_idx: int) -> list[Event]:
        """Return events up to this turn in time order; one without a turn counts from the start."""
        due = [event for event in self._events if (event.at_turn or 0) <= turn_idx]
        return sorted(due, key=lambda event: event.at_turn or 0)

    def _run(self, phase: Phase, state: CallState, view: TurnView | None = None) -> list[Finding]:
        """Run every check. A detector that fails degrades the call; it does not stop the audit."""
        context = CallContext(phase, self._call, self._policy.thresholds, state, view)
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
