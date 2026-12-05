"""Command-line entry point for CallGuard."""

import io as stdio
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Annotated

import orjson
import typer
from rich.console import Console

from callguard.bench import suite
from callguard.engine.files import audit_file
from callguard.engine.guard import check_proposed_utterance
from callguard.engine.streaming import StreamingAuditor
from callguard.eval import pipeline
from callguard.eval.report import markdown, render_scorecard, write_report
from callguard.generator.archetypes import SeedError, load_seeds
from callguard.generator.build import SPLITS, make_split, manifest
from callguard.io import load
from callguard.ledger.store import Ledger
from callguard.policy.loader import PolicyError, PolicySet, load_policies
from callguard.schema import CallRecord, GuardAction, RejectRecord, VerdictLevel
from callguard.semantic.classifier import MODELS_DIR, ClassifierModel, load_model

app = typer.Typer(no_args_is_help=True, add_completion=False)
io_app = typer.Typer(no_args_is_help=True, help="Inspect input files.")
app.add_typer(io_app, name="io")
ledger_app = typer.Typer(no_args_is_help=True, help="Check the audit ledger.")
app.add_typer(ledger_app, name="ledger")


@app.callback()
def main() -> None:
    """Audit AI voice agent calls against declarative safety policies."""
    # Windows consoles may default to a legacy code page that cannot print rupee signs or Hindi.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, stdio.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


@app.command("run-all")
def run_all(
    reports_dir: Annotated[Path, typer.Option(help="Directory that receives the reports.")] = Path(
        "reports"
    ),
    input_file: Annotated[
        Path | None, typer.Option("--input", help="Audit this JSONL or text file instead.")
    ] = None,
    include_blind: Annotated[
        bool, typer.Option(help="Also evaluate the held-out set in data/blind (aggregates only).")
    ] = False,
    workers: Annotated[
        int | None, typer.Option(help="Worker processes; default: CPUs, at most 8.")
    ] = None,
    invariants: Annotated[bool, typer.Option(help="Run the invariant self-check.")] = True,
) -> None:
    """Generate the test split, audit, evaluate, self-check, benchmark and write the report.

    Exits 1 if the data differs from the manifest or an invariant test fails.
    """
    report = pipeline.run_all(
        input_file=input_file,
        include_blind=include_blind,
        workers=workers,
        run_invariants=invariants,
        ledger=reports_dir / "ledger.db",
    )
    json_path, md_path = write_report(report, reports_dir)
    render_scorecard(report, Console())
    typer.echo(f"Wrote {json_path.as_posix()} and {md_path.as_posix()}")
    if report["status"] != "complete":
        raise typer.Exit(1)


@app.command("eval")
def evaluate_split(
    split: Annotated[str, typer.Option(help="train, dev, test or blind.")],
    out: Annotated[Path, typer.Option(help="Result file, .md or .json.")],
    workers: Annotated[int | None, typer.Option(help="Worker processes.")] = None,
) -> None:
    """Audit and evaluate one split. For blind only aggregate numbers are written, never calls."""
    data = Path("data")
    if split == "blind":
        files = pipeline.blind_files(data)
    elif split in ("train", "dev", "test"):
        files = [data / "generated" / f"{split}.jsonl"]
        if not files[0].exists():
            typer.echo(f"Run `callguard generate --split {split}` first.", err=True)
            raise typer.Exit(2)
    else:
        typer.echo("Unknown split. Choose train, dev, test or blind.", err=True)
        raise typer.Exit(2)
    runner = pipeline.Pipeline(data, Path("policies"), workers)
    with runner.stage("evaluate"):
        runner.report["sections"]["detection"] = {split: pipeline.evaluate_files(runner, files)}
    runner.report["mode"] = f"eval {split}"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".json":
        out.write_bytes(orjson.dumps(runner.report, option=orjson.OPT_INDENT_2))
    else:
        out.write_text(markdown(runner.report), encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {out.as_posix()}")


@ledger_app.command("verify")
def ledger_verify(
    db: Annotated[Path, typer.Option(help="Ledger file.")] = Path("reports/ledger.db"),
    entries: Annotated[int | None, typer.Option(help="Anchor: expected number of entries.")] = None,
    head: Annotated[str | None, typer.Option(help="Anchor: expected head hash.")] = None,
) -> None:
    """Recompute the hash chain. Exits 1 if anything was changed, deleted or reordered.

    Without an anchor a cut-off end cannot be noticed; pass --entries and --head from the report.
    """
    if not db.exists():
        typer.echo(f"No ledger at {db.as_posix()}", err=True)
        raise typer.Exit(2)
    anchor = (entries, head) if entries is not None and head is not None else None
    with Ledger(db) as store:
        check = store.verify(anchor)
    where = f" at entry {check.at_seq}" if check.at_seq else ""
    status = "OK" if check.ok else f"TAMPERED: {check.problem}{where}"
    typer.echo(f"{status}  entries {check.entries}  head {check.head}")
    if not check.ok:
        raise typer.Exit(1)


@app.command("bench")
def bench(
    out: Annotated[Path, typer.Option(help="JSON file for the results.")] = Path(
        "reports/bench.json"
    ),
    calls: Annotated[int, typer.Option(help="Calls of the test split to use.")] = 2000,
) -> None:
    """Longer benchmark: 1 and N workers, latency per turn, live simulation at several loads."""
    report = suite.benchmark(calls)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(orjson.dumps(report, option=orjson.OPT_INDENT_2))
    for line in suite.bench_lines(report):
        typer.echo(line)
    typer.echo(f"Wrote {out.as_posix()}")


@io_app.command("validate")
def io_validate(
    file: Annotated[Path, typer.Argument(help="JSONL file or plain-text transcript.")],
) -> None:
    """Check a file against the schema and print only counts and error types.

    Never prints transcript text, field values, call ids or unknown keys, so it is safe to run on a
    held-out set. Exits 1 if any record was rejected and 2 if the file cannot be read.
    """
    valid = 0
    warnings: Counter[str] = Counter()
    errors: defaultdict[str, list[int]] = defaultdict(list)
    rejected = 0
    try:
        for record in load(file):
            if isinstance(record, RejectRecord):
                rejected += 1
                for error in record.errors:
                    errors[re.sub(r"\d+", "*", error)].append(record.line_no)
            else:
                valid += 1
                warnings.update(record.warnings)
    except OSError as error:
        typer.echo(f"Cannot read the file: {type(error).__name__}", err=True)
        raise typer.Exit(2) from None
    typer.echo(f"records {valid + rejected}  valid {valid}  rejected {rejected}")
    for warning, count in sorted(warnings.items()):
        typer.echo(f"warning  {warning} x{count}")
    for error_type, lines in sorted(errors.items()):
        unique = sorted(set(lines))
        shown = ", ".join(map(str, unique[:10])) + (", ..." if len(unique) > 10 else "")
        typer.echo(f"error    {error_type} x{len(lines)} (lines {shown})")
    if rejected:
        raise typer.Exit(1)


PoliciesOption = Annotated[Path, typer.Option(help="Directory with the policy files.")]
ModelsOption = Annotated[
    Path, typer.Option(help="Semantic models; the vocabulary alone if missing or altered.")
]


@app.command("audit")
def audit(
    input_file: Annotated[Path, typer.Option("--input", help="JSONL file or plain-text call.")],
    out: Annotated[Path, typer.Option(help="JSONL file that receives one result per record.")],
    policies: PoliciesOption = Path("policies"),
    models: ModelsOption = MODELS_DIR,
) -> None:
    """Audit every call in a file.

    Prints only counts. Exits 0 when the audit ran, whatever the verdicts are, and 2 if the input or
    the policy cannot be used.
    """
    policy = _load_policy(policies)
    try:
        summary = audit_file(input_file, out, policy, _load_model(policy, models))
    except OSError as error:
        typer.echo(f"Cannot read or write the files: {type(error).__name__}", err=True)
        raise typer.Exit(2) from None
    verdicts = "  ".join(f"{level.value} {summary.verdicts[level.value]}" for level in VerdictLevel)
    typer.echo(f"records {summary.records}  rejected {summary.rejected}  {verdicts}")
    typer.echo(f"degraded {summary.degraded}  policy {policy.sha256[:12]}")
    typer.echo(f"Wrote {out.as_posix()}")


@app.command("generate")
def generate(
    split: Annotated[str, typer.Option(help="all, train, dev, test or sample.")] = "all",
    out: Annotated[Path, typer.Option(help="Directory for train, dev and test.")] = Path(
        "data/generated"
    ),
    seeds: Annotated[Path, typer.Option(help="Directory with the scenario grammars.")] = Path(
        "data/seeds"
    ),
    check: Annotated[
        bool, typer.Option(help="Write nothing, only compare with data/manifest.json.")
    ] = False,
) -> None:
    """Generate labelled calls. The same seed files always give the same bytes.

    Only a run over all splits writes the manifest; a single split is compared with it. Exits 1 if
    the generated data is not what the manifest describes.
    """
    if split != "all" and split not in SPLITS:
        typer.echo(f"Unknown split. Choose all, {', '.join(SPLITS)}.", err=True)
        raise typer.Exit(2)
    data_dir = seeds.parent
    manifest_path = data_dir / "manifest.json"
    try:
        grammar = load_seeds(seeds)
        expected = orjson.loads(manifest_path.read_bytes()) if manifest_path.exists() else None
        entries = {}
        for name in SPLITS if split == "all" else [split]:
            files, entries[name] = make_split(grammar, name)
            typer.echo(f"{name}: {entries[name]['calls']} calls, {entries[name]['turns']} turns")
            if not check:
                directory = data_dir / "sample" if name == "sample" else out
                directory.mkdir(parents=True, exist_ok=True)
                for file_name, content in files.items():
                    (directory / file_name).write_bytes(content)
        if split == "all" and not check:
            manifest_path.write_bytes(manifest(entries, seeds))
            typer.echo(f"Wrote {manifest_path.as_posix()}")
            return
    except (OSError, SeedError, orjson.JSONDecodeError) as error:
        typer.echo(f"Cannot generate: {type(error).__name__}: {error}", err=True)
        raise typer.Exit(2) from None
    if expected is None or any(expected["splits"][name] != entries[name] for name in entries):
        typer.echo("The generated data differs from the manifest.", err=True)
        raise typer.Exit(1)
    typer.echo("The generated data matches the manifest.")


# Distinct from 1 (crash) and 2 (wrong usage), so that a caller cannot mistake those for a decision.
_GUARD_EXIT_CODES = {GuardAction.ALLOW: 0, GuardAction.REVIEW: 3, GuardAction.BLOCK: 4}


@app.command("guard")
def guard(
    state: Annotated[Path, typer.Option(help="The call so far: one call as JSON or plain text.")],
    text: Annotated[str, typer.Option(help="What the agent is about to say.")],
    policies: PoliciesOption = Path("policies"),
    models: ModelsOption = MODELS_DIR,
) -> None:
    """Decide whether the agent may say something next.

    The call so far is replayed, then the utterance is judged with the same detectors as an audit.
    Prints the decision as JSON. Exits 0 for ALLOW, 3 for REVIEW and 4 for BLOCK.
    """
    policy = _load_policy(policies)
    try:
        records = list(load(state))
    except OSError as error:
        typer.echo(f"Cannot read the state: {type(error).__name__}", err=True)
        raise typer.Exit(2) from None
    if len(records) != 1 or not isinstance(records[0], CallRecord):
        errors = [e for r in records if isinstance(r, RejectRecord) for e in r.errors]
        typer.echo(f"The state must hold one valid call. {'; '.join(errors)}".strip(), err=True)
        raise typer.Exit(2)
    auditor = StreamingAuditor(records[0], policy, model=_load_model(policy, models))
    for turn in records[0].turns:
        auditor.on_turn(turn)
    decision = check_proposed_utterance(auditor, text)
    typer.echo(orjson.dumps(decision.model_dump(mode="json"), option=orjson.OPT_INDENT_2).decode())
    raise typer.Exit(_GUARD_EXIT_CODES[decision.action])


def _load_model(policy: PolicySet, directory: Path) -> ClassifierModel:
    model = load_model(policy.lexicon, directory)
    if model.degraded:
        typer.echo(f"Semantic models not used ({model.degraded}); vocabulary only.", err=True)
    return model


def _load_policy(directory: Path) -> PolicySet:
    try:
        return load_policies(directory)
    except PolicyError as error:
        typer.echo(f"Invalid policy: {error}", err=True)
        raise typer.Exit(2) from None


if __name__ == "__main__":
    app()
