"""FastAPI application and REST endpoints (SPEC 15).

Every response is built from masked data: verdicts are masked when they are made (I8) and transcript
text is passed through ``mask()`` before it leaves. Policies applied here are held in memory; a
restart returns to the files on disk.
"""

from collections import Counter, OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import orjson
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from callguard.api.ws import register_stream
from callguard.engine.auditor import audit_call
from callguard.engine.guard import check_proposed_utterance
from callguard.engine.streaming import StreamingAuditor
from callguard.eval.stats import percentile
from callguard.generator.archetypes import load_seeds
from callguard.generator.build import make_call
from callguard.io import describe_errors, parse_transcript
from callguard.policy.loader import PolicyError, PolicySet, load_policies, parse_policies
from callguard.policy.reload import PolicyStore
from callguard.redact import mask
from callguard.schema import CallRecord, RejectRecord, Verdict, VerdictLevel
from callguard.semantic.classifier import MODELS_DIR, ClassifierModel, load_model

STATIC = Path(__file__).parent / "static"
KEPT_CALLS = 1000
SHADOW_EXAMPLES = 20
LIVE_POOL = 200  # single-language calls generated for the live wall


class GuardRequest(BaseModel):
    """The call so far and what the agent is about to say."""

    context: CallRecord
    proposed_text: str = Field(min_length=1)


class PolicyFiles(BaseModel):
    """Policy files by name; files not given keep their current content."""

    files: dict[str, str]


class Service:
    """Everything the endpoints share: policy store, model, recent results, counters."""

    def __init__(self, policies: Path, models: Path, data: Path, reports: Path) -> None:
        """Load policy, model and the sample calls used by the policy lab and the live wall."""
        self.policy_dir, self.data, self.reports = policies, data, reports
        self.files = {p.name: p.read_text("utf-8") for p in sorted(policies.glob("*.yaml"))}
        self.store = PolicyStore(load_policies(policies))
        self.model: ClassifierModel = load_model(self.store.current.lexicon, models)
        self.calls: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.verdicts: Counter[str] = Counter()
        self.latencies: list[float] = []
        self.history = [self._version("loaded from disk")]
        sample = data / "sample" / "calls.jsonl"
        self.sample = [
            CallRecord.model_validate(orjson.loads(line))
            for line in (sample.read_bytes().splitlines() if sample.exists() else [])
        ]
        self._pools: dict[str, list[CallRecord]] = {}

    def calls_in(self, language: str) -> list[CallRecord]:
        """Return the calls for the live wall: the sample, or single-language calls.

        The sample mixes languages within a call, as the generator's splits do. "en" and "hi-en"
        are generated once, on first use, with every sentence in that language.
        """
        only = {"en": "en", "hi-en": "hing"}.get(language)
        if only is None:
            return self.sample
        if language not in self._pools:
            seeds = load_seeds(self.data / "seeds")
            self._pools[language] = [
                CallRecord.model_validate(make_call(seeds, f"live-{language}", i, only=only))
                for i in range(LIVE_POOL)
            ]
        return self._pools[language]

    def _version(self, note: str) -> dict[str, str]:
        return {
            "sha": self.store.current.sha256,
            "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "note": note,
        }

    def audit(self, call: CallRecord) -> dict[str, Any]:
        """Audit a call, remember the masked result and return it."""
        started = perf_counter()
        verdict = audit_call(call, self.store.current, model=self.model)
        self.latencies = [*self.latencies[-9999:], (perf_counter() - started) * 1000]
        self.verdicts[verdict.verdict.value] += 1
        result = {
            "verdict": verdict.model_dump(mode="json"),
            "turns": [
                {"idx": t.idx, "speaker": t.speaker.value, "text": mask(t.text)} for t in call.turns
            ],
            "warnings": list(call.warnings),
        }
        self.calls[call.call_id] = result
        self.calls.move_to_end(call.call_id)
        while len(self.calls) > KEPT_CALLS:
            self.calls.popitem(last=False)
        return result

    def candidate(self, files: dict[str, str]) -> tuple[dict[str, str], PolicySet]:
        """Return the merged files and their validated policy set; raise PolicyError if invalid."""
        unknown = sorted(set(files) - set(self.files))
        if unknown:
            raise PolicyError(f"unknown policy files: {', '.join(unknown)}")
        merged = {**self.files, **files}
        return merged, parse_policies(merged)


def create_app(
    policies: Path = Path("policies"),
    models: Path = MODELS_DIR,
    data: Path = Path("data"),
    reports: Path = Path("reports"),
) -> FastAPI:
    """Build the application. All paths are relative to the working directory by default."""
    service = Service(policies, models, data, reports)
    app = FastAPI(title="CallGuard", version="0.1.0")
    app.state.service = service

    @app.get("/v1/healthz")
    def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "policy_sha": service.store.current.sha256,
            "model_sha": service.model.sha,
            "model_degraded": service.model.degraded,
        }

    @app.post("/v1/audit")
    async def audit(request: Request) -> dict[str, Any]:
        """Audit one call: JSON in the input format, or a plain-text transcript."""
        body = await request.body()
        if "json" in request.headers.get("content-type", ""):
            try:
                call = CallRecord.model_validate(orjson.loads(body))
            except orjson.JSONDecodeError:
                raise HTTPException(422, "The body is not valid JSON.") from None
            except ValidationError as error:
                raise HTTPException(422, list(describe_errors(error))) from None
        else:
            record = parse_transcript(body)
            if isinstance(record, RejectRecord):
                raise HTTPException(422, list(record.errors))
            call = record
        return service.audit(call)

    @app.post("/v1/guard")
    def guard(request: GuardRequest) -> dict[str, Any]:
        """Decide whether the agent may say ``proposed_text`` next."""
        auditor = StreamingAuditor(request.context, service.store.current, model=service.model)
        for turn in request.context.turns:
            auditor.on_turn(turn)
        return check_proposed_utterance(auditor, request.proposed_text).model_dump(mode="json")

    @app.get("/v1/calls/{call_id}")
    def call(call_id: str) -> dict[str, Any]:
        """Return the masked result of a call audited through this API."""
        if call_id not in service.calls:
            raise HTTPException(404, f"No call {call_id} was audited since the server started.")
        return service.calls[call_id]

    @app.get("/v1/metrics")
    def metrics() -> dict[str, Any]:
        """Return the latest report of `make run` and the counters of this server."""
        path = service.reports / "report.json"
        source = "latest make run"
        if not path.exists():  # a fresh demo container: show the committed reference run
            snapshots = sorted(Path("docs/results").glob("report_*.json"))
            path = snapshots[-1] if snapshots else path
            source = f"reference run {path.name}"
        report = orjson.loads(path.read_bytes()) if path.exists() else None
        latencies = service.latencies
        return {
            "report": report,
            "report_source": source if report else None,
            "server": {
                "audited": sum(service.verdicts.values()),
                "verdicts": {level.value: service.verdicts[level.value] for level in VerdictLevel},
                "p99_ms": percentile(latencies, 99) if latencies else None,
            },
        }

    @app.get("/v1/policies")
    def policies_view() -> dict[str, Any]:
        return {
            "sha": service.store.current.sha256,
            "files": service.files,
            "history": service.history,
            "rules": [
                {
                    "id": rule.id,
                    "title": rule.title,
                    "severity": str(rule.severity),
                    "scope": str(rule.scope),
                    "citation": rule.citation,
                }
                for rule in service.store.current.rules_for(None, None)
            ],
        }

    @app.post("/v1/policies/validate")
    def validate(request: PolicyFiles) -> dict[str, Any]:
        try:
            _, candidate = service.candidate(request.files)
        except PolicyError as error:
            return {"valid": False, "errors": str(error).splitlines()}
        return {"valid": True, "errors": [], "sha": candidate.sha256}

    @app.post("/v1/policies/shadow-diff")
    def shadow_diff(request: PolicyFiles) -> dict[str, Any]:
        """Audit the sample calls with the current and the edited policy and compare verdicts."""
        try:
            _, candidate = service.candidate(request.files)
        except PolicyError as error:
            raise HTTPException(422, str(error).splitlines()) from None
        return shadow(service, candidate)

    @app.post("/v1/policies/apply")
    def apply(request: PolicyFiles) -> dict[str, Any]:
        try:
            merged, _ = service.candidate(request.files)
            applied = service.store.apply(merged)
        except PolicyError as error:
            raise HTTPException(422, str(error).splitlines()) from None
        service.files = merged
        service.history.append(service._version("applied in the policy lab"))
        return {"sha": applied.sha256, "history": service.history}

    register_stream(app, service)

    if STATIC.exists():
        app.mount("/static", StaticFiles(directory=STATIC), name="static")

        @app.middleware("http")
        async def revalidate(request: Request, call_next: Any) -> Any:  # noqa: ANN401
            # The console is a few small files; always revalidating them means a browser never
            # runs a stale module against a newer server.
            response = await call_next(request)
            if request.url.path == "/" or request.url.path.startswith("/static/"):
                response.headers["Cache-Control"] = "no-cache"
            return response

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(STATIC / "index.html")

    @app.exception_handler(ValidationError)
    def invalid(_: Request, error: ValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": list(describe_errors(error))})

    return app


def shadow(service: Service, candidate: PolicySet) -> dict[str, Any]:
    """Return the old→new verdict matrix on the sample calls and up to 20 masked examples."""
    levels = [level.value for level in VerdictLevel]
    matrix = {old: dict.fromkeys(levels, 0) for old in levels}
    examples: list[dict[str, Any]] = []
    for call in service.sample:
        old = audit_call(call, service.store.current, model=service.model)
        new = audit_call(call, candidate, model=service.model)
        matrix[old.verdict.value][new.verdict.value] += 1
        if (old.verdict != new.verdict or _rules(old) != _rules(new)) and len(
            examples
        ) < SHADOW_EXAMPLES:
            examples.append(
                {
                    "call_id": call.call_id,
                    "old": old.verdict.value,
                    "new": new.verdict.value,
                    "added": sorted(_rules(new) - _rules(old)),
                    "removed": sorted(_rules(old) - _rules(new)),
                    "evidence": [
                        f.evidence for f in new.findings if f.rule_id in _rules(new) - _rules(old)
                    ][:3],
                }
            )
    changed = sum(matrix[o][n] for o in levels for n in levels if o != n)
    return {
        "calls": len(service.sample),
        "changed": changed,
        "matrix": matrix,
        "examples": examples,
    }


def _rules(verdict: Verdict) -> set[str]:
    return {f.rule_id for f in verdict.findings}


def main_app() -> FastAPI:
    """Entry point for uvicorn: ``uvicorn callguard.api.app:main_app --factory``."""
    return create_app()
