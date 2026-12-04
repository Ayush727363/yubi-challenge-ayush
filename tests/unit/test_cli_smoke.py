"""Smoke tests: the pinned runtime imports and the stub pipeline runs end to end."""

import importlib
from importlib.metadata import version
from pathlib import Path

import orjson
import pytest
from typer.testing import CliRunner

from callguard import __version__
from callguard.cli import app


def test_version_matches_package_metadata() -> None:
    assert __version__ == version("callguard")


@pytest.mark.parametrize(
    "library",
    [
        "fastapi",
        "numpy",
        "onnxruntime",
        "orjson",
        "pydantic",
        "rich",
        "tokenizers",
        "typer",
        "uvicorn",
        "yaml",
    ],
)
def test_runtime_dependency_imports(library: str) -> None:
    importlib.import_module(library)


def test_run_all_writes_stub_report_without_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CALLGUARD_GIT_SHA", "abc123")
    reports = tmp_path / "reports"

    result = CliRunner().invoke(app, ["run-all", "--reports-dir", str(reports)])

    assert result.exit_code == 0, result.output
    assert "STUB" in result.output
    report = orjson.loads((reports / "report.json").read_bytes())
    assert report["status"] == "stub"
    assert report["environment"]["git_sha"] == "abc123"
    assert report["sections"]
    assert all(value is None for value in report["sections"].values())
