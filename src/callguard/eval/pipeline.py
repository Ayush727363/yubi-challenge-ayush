"""The full pipeline behind `make run`: generate, audit, evaluate, self-check, benchmark, report.

Every stage is timed against a budget, so a slow stage shows up in the report instead of silently
pushing `make run` over its three minutes.
"""

import os
import platform
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from typing import Any

import orjson

from callguard import __version__
from callguard.bench.throughput import headroom, measure_latency
from callguard.engine.batch import audit_many, default_workers
from callguard.eval.metrics import RuleInfo, drift, evaluate
from callguard.generator.archetypes import load_seeds
from callguard.generator.build import make_split
from callguard.io import load
from callguard.policy.loader import SYSTEM_RULES, PolicySet, load_policies
from callguard.schema import CallRecord, Verdict

# Seconds per stage on the reference laptop with room to spare; exceeding one is reported.
BUDGET_S = {"generate": 20, "audit": 60, "evaluate": 10, "blind": 30, "invariants": 60, "bench": 20}
BENCH_CALLS = 300
LEXICON_MODEL_SHA = "lexicon"


class Pipeline:
    """Collects the report while the stages run."""

    def __init__(self, data: Path, policies: Path, workers: int | None) -> None:
        """Remember where data and policies are; nothing is loaded yet."""
        self.data, self.policies = data, policies
        self.workers = workers or default_workers()
        self.policy: PolicySet = load_policies(policies)
        self.stages: dict[str, dict[str, Any]] = {}
        started = datetime.now(UTC)
        self.report: dict[str, Any] = {
            "status": "complete",
            "run_id": started.strftime("%Y%m%dT%H%M%SZ"),
            "generated_at": started.isoformat(),
            "callguard_version": __version__,
            "environment": environment(self.policy, data),
            "stages": self.stages,
            "sections": {},
        }

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Time a stage and compare it with its budget."""
        started = perf_counter()
        try:
            yield
        finally:
            seconds = round(perf_counter() - started, 2)
            budget = BUDGET_S.get(name)
            self.stages[name] = {
                "seconds": seconds,
                "budget_s": budget,
                "over_budget": budget is not None and seconds > budget,
            }

    def rules(self) -> dict[str, RuleInfo]:
        """Return severity and scope of every evaluated rule (newest version)."""
        return {
            rule.id: RuleInfo(str(rule.severity), str(rule.scope))
            for rule in self.policy.rules_for(None, None)
            if rule.id not in SYSTEM_RULES
        }

    def audit(self, calls: list[CallRecord]) -> tuple[list[Verdict], float]:
        """Audit calls on the worker processes; return verdicts and wall seconds."""
        started = perf_counter()
        verdicts = audit_many(calls, self.policies, self.workers)
        return verdicts, perf_counter() - started


def run_all(
    data: Path = Path("data"),
    policies: Path = Path("policies"),
    input_file: Path | None = None,
    include_blind: bool = False,
    workers: int | None = None,
    run_invariants: bool = True,
) -> dict[str, Any]:
    """Run the pipeline and return the report. ``input_file`` audits that file instead of test."""
    pipeline = Pipeline(data, policies, workers)
    sections = pipeline.report["sections"]
    if input_file is not None:
        sections["input"] = _audit_input(pipeline, input_file)
        pipeline.report["mode"] = "input"
        return pipeline.report
    pipeline.report["mode"] = "evaluation"
    with pipeline.stage("generate"):
        calls, data_ok = _test_split(data)
    sections["data"] = {"split": "test", "calls": len(calls), "matches_manifest": data_ok}
    with pipeline.stage("audit"):
        verdicts, seconds = pipeline.audit(calls)
    with pipeline.stage("evaluate"):
        sections["detection"] = {"test": evaluate(calls, verdicts, pipeline.rules())}
        sections["drift"] = drift(calls, verdicts)
    if include_blind:
        with pipeline.stage("blind"):
            sections["detection"]["blind"] = evaluate_files(pipeline, blind_files(data))
    else:
        sections["detection"]["blind"] = {"skipped": "blind evaluation is off (--include-blind)"}
    sections["semantic"] = {"skipped": "semantic models are added in S8; the lexicon (M0) is used"}
    if run_invariants:
        with pipeline.stage("invariants"):
            sections["invariants"] = run_invariant_suite()
    with pipeline.stage("bench"):
        sections["performance"] = _bench(pipeline, calls, verdicts, seconds)
    if not data_ok or sections.get("invariants", {}).get("failed"):
        pipeline.report["status"] = "failed"
    return pipeline.report


def _test_split(data: Path) -> tuple[list[CallRecord], bool]:
    """Generate the test split, store it, and check it against the committed manifest."""
    files, entry = make_split(load_seeds(data / "seeds"), "test")
    out = data / "generated"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (out / name).write_bytes(content)
    manifest = orjson.loads((data / "manifest.json").read_bytes())
    calls = _calls(out / "test.jsonl")
    return calls, manifest["splits"]["test"] == entry


def _calls(path: Path) -> list[CallRecord]:
    return [record for record in load(path) if isinstance(record, CallRecord)]


def blind_files(data: Path) -> list[Path]:
    """Return the held-out files. Only their aggregate results may ever be looked at."""
    return sorted((data / "blind").glob("*.jsonl"))


def evaluate_files(pipeline: Pipeline, files: list[Path]) -> dict[str, Any]:
    """Audit and evaluate files with labels. Returns aggregates only, never call content."""
    if not files:
        return {"skipped": "no files"}
    records = [record for path in files for record in load(path)]
    calls = [r for r in records if isinstance(r, CallRecord)]
    verdicts, _ = pipeline.audit(calls)
    result = evaluate(calls, verdicts, pipeline.rules())
    result["rejected_records"] = len(records) - len(calls)
    result["files_sha256"] = {p.name: sha256(p.read_bytes()).hexdigest() for p in files}
    return result


def _audit_input(pipeline: Pipeline, path: Path) -> dict[str, Any]:
    """Audit a user's file. Evaluation sections appear only if its calls carry labels."""
    with pipeline.stage("audit"):
        records = list(load(path))
        calls = [r for r in records if isinstance(r, CallRecord)]
        verdicts, _ = pipeline.audit(calls)
    result: dict[str, Any] = {
        "file": path.name,
        "records": len(records),
        "rejected": len(records) - len(calls),
        "verdicts": dict(Counter(v.verdict.value for v in verdicts)),
        "findings_per_rule": dict(
            sorted(Counter(f.rule_id for v in verdicts for f in v.findings).items())
        ),
    }
    if any(call.labels for call in calls):
        with pipeline.stage("evaluate"):
            result["detection"] = evaluate(calls, verdicts, pipeline.rules())
    return result


def _bench(
    pipeline: Pipeline, calls: list[CallRecord], verdicts: list[Verdict], seconds: float
) -> dict[str, Any]:
    latency = measure_latency(calls[:BENCH_CALLS], pipeline.policy)
    turns = sum(len(call.turns) for call in calls)
    parallel = turns / seconds if seconds else None
    return {
        "latency_one_core": latency,
        "throughput": {
            "workers": pipeline.workers,
            "calls": len(calls),
            "turns": turns,
            "seconds": round(seconds, 3),
            "turns_per_s": parallel,
            "calls_per_s": len(calls) / seconds if seconds else None,
            "note": "wall clock of the audit stage, including starting the worker processes",
        },
        "headroom": headroom(parallel),
    }


def run_invariant_suite() -> dict[str, Any]:
    """Run the invariant tests in a subprocess and return their counts."""
    command = [sys.executable, "-m", "pytest", "-m", "invariants", "-q", "-n", "auto"]
    command += ["--no-header", "tests/invariants"]
    try:
        result = subprocess.run(  # noqa: S603 - fixed command, no user input
            command, capture_output=True, text=True, timeout=300, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"error": type(error).__name__, "failed": 1}
    counts = {
        word: int(number)
        for number, word in re.findall(r"(\d+) (passed|failed|skipped|errors?)", result.stdout)
    }
    failed = counts.get("failed", 0) + counts.get("error", 0) + counts.get("errors", 0)
    if result.returncode != 0 or not counts.get("passed"):
        failed = max(failed, 1)  # a suite that could not run is a failed self-check
    return {
        "passed": counts.get("passed", 0),
        "failed": failed,
        "skipped": counts.get("skipped", 0),
        "exit_code": result.returncode,
    }


def environment(policy: PolicySet, data: Path) -> dict[str, Any]:
    """Describe the machine, versions and inputs of the run."""
    manifest_path = data / "manifest.json"
    manifest = orjson.loads(manifest_path.read_bytes()) if manifest_path.exists() else {}
    return {
        "git_sha": os.environ.get("CALLGUARD_GIT_SHA", "unknown"),
        "python": platform.python_version(),
        "os": platform.platform(),
        "machine": platform.machine(),
        "cpu": _cpu_model(),
        "cpu_count": os.cpu_count(),
        "ram_gb": _ram_gb(),
        "numpy": _version("numpy"),
        "onnxruntime": _version("onnxruntime"),
        "policy_sha256": policy.sha256,
        "model_sha": LEXICON_MODEL_SHA,
        "seed_files_sha256": manifest.get("seed_files_sha256"),
        "generator_seeds": "test:0 to test:1999 (random.Random per call)",
        "hypothesis_profile": os.environ.get("HYPOTHESIS_PROFILE", "default"),
    }


def _version(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _ram_gb() -> float | None:
    sysconf = getattr(os, "sysconf", None)  # not on Windows
    try:
        total = int(sysconf("SC_PHYS_PAGES")) * int(sysconf("SC_PAGE_SIZE")) if sysconf else 0
    except (ValueError, OSError):
        return None
    return round(total / 2**30, 1) if total else None
