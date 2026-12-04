"""Command-line entry point for CallGuard."""

import io as stdio
import os
import platform
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import orjson
import typer
from rich.console import Console
from rich.table import Table

from callguard import __version__
from callguard.io import load
from callguard.schema import RejectRecord

app = typer.Typer(no_args_is_help=True, add_completion=False)
io_app = typer.Typer(no_args_is_help=True, help="Inspect input files.")
app.add_typer(io_app, name="io")

# Report sections and the PLAN phase that implements each one.
_PENDING_SECTIONS = {
    "detection": "P6",
    "invariants": "P6",
    "semantic": "P7",
    "performance": "P8",
}


@app.callback()
def main() -> None:
    """Audit AI voice agent calls against declarative safety policies."""
    # Windows consoles may default to a legacy code page that cannot print rupee signs or Hindi.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, stdio.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


@app.command("run-all")
def run_all(
    reports_dir: Annotated[Path, typer.Option(help="Directory that receives report.json.")] = Path(
        "reports"
    ),
) -> None:
    """Run the full pipeline. Stub: writes a report with no measurements."""
    report = _stub_report()
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / "report.json"
    path.write_bytes(orjson.dumps(report, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE))
    _print_scorecard(report, Console())
    typer.echo(f"Wrote {path.as_posix()}")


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


def _stub_report() -> dict[str, Any]:
    """Return run metadata plus a null for every section that is not implemented yet."""
    now = datetime.now(UTC)
    return {
        "status": "stub",
        "run_id": now.strftime("%Y%m%dT%H%M%S.%fZ"),
        "generated_at": now.isoformat(),
        "callguard_version": __version__,
        "environment": {
            "git_sha": os.environ.get("CALLGUARD_GIT_SHA", "unknown"),
            "python": platform.python_version(),
            "os": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "sections": dict.fromkeys(_PENDING_SECTIONS),
    }


def _print_scorecard(report: dict[str, Any], console: Console) -> None:
    """Render the scorecard; sections without data are shown as not implemented."""
    table = Table(title="CallGuard scorecard (STUB)")
    table.add_column("Section")
    table.add_column("Result")
    for section, phase in _PENDING_SECTIONS.items():
        table.add_row(section, f"not implemented ({phase})")
    console.print(table)
    console.print(f"run {report['run_id']}  git {report['environment']['git_sha']}")


if __name__ == "__main__":
    app()
