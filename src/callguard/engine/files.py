"""Audits a whole file of calls and writes one result line per input record."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import orjson

from callguard.engine.auditor import audit_call
from callguard.io import load
from callguard.policy.loader import PolicySet
from callguard.schema import AuditResult, CallRecord
from callguard.semantic.model import SemanticModel


@dataclass(slots=True)
class AuditSummary:
    """Counts over one audited file. Holds no transcript content."""

    records: int = 0
    rejected: int = 0
    degraded: int = 0
    verdicts: Counter[str] = field(default_factory=Counter)


def audit_file(
    source: Path, target: Path, policy: PolicySet, model: SemanticModel | None = None
) -> AuditSummary:
    """Audit every record of ``source`` into ``target``, in input order.

    Invariant: one output line per input record, whether it was audited or rejected. The target
    appears only when it is complete, so an interrupted run leaves no half file behind.
    """
    summary = AuditSummary()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.partial")
    try:
        with partial.open("wb") as file:
            for result in _results(source, policy, model):
                _count(summary, result)
                line = result.model_dump(mode="json")
                file.write(orjson.dumps(line, option=orjson.OPT_APPEND_NEWLINE))
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return summary


def _results(source: Path, policy: PolicySet, model: SemanticModel | None) -> Iterator[AuditResult]:
    for record in load(source):
        if isinstance(record, CallRecord):
            yield AuditResult(verdict=audit_call(record, policy, model=model))
        else:
            yield AuditResult(reject=record)


def _count(summary: AuditSummary, result: AuditResult) -> None:
    summary.records += 1
    if result.verdict is None:
        summary.rejected += 1
        return
    summary.verdicts[result.verdict.verdict.value] += 1
    summary.degraded += result.verdict.degraded
