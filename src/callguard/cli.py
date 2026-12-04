"""Command-line entry point for CallGuard."""

import os
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import orjson
import typer
from rich.console import Console
from rich.table import Table

from callguard import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False)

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
    # An explicit callback keeps `run-all` a named subcommand: typer would otherwise
    # collapse a one-command app and reject `callguard run-all`.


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
