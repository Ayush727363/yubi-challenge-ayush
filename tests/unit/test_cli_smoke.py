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


def test_run_all_audits_a_given_file_and_evaluates_its_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CALLGUARD_GIT_SHA", "abc123")
    reports = tmp_path / "reports"
    sample = Path(__file__).resolve().parents[2] / "data" / "sample" / "calls.jsonl"
    command = ["run-all", "--reports-dir", str(reports), "--input", str(sample), "--workers", "1"]

    result = CliRunner().invoke(app, command)

    assert result.exit_code == 0, result.output
    report = orjson.loads((reports / "report.json").read_bytes())
    assert report["status"] == "complete"
    assert report["environment"]["git_sha"] == "abc123"
    audited = report["sections"]["input"]
    assert audited["records"] == 200
    assert sum(audited["verdicts"].values()) == 200
    assert audited["detection"]["calls"] == 200
    assert "Detection: your labels" in (reports / "report.md").read_text(encoding="utf-8")


def test_run_all_without_labels_skips_evaluation(tmp_path: Path) -> None:
    transcript = tmp_path / "call.txt"
    transcript.write_text("AGENT: Hello, this call is recorded.\nCUSTOMER: ok\n", encoding="utf-8")
    command = ["run-all", "--reports-dir", str(tmp_path), "--input", str(transcript)]

    result = CliRunner().invoke(app, command)

    assert result.exit_code == 0, result.output
    audited = orjson.loads((tmp_path / "report.json").read_bytes())["sections"]["input"]
    assert audited["records"] == 1
    assert "detection" not in audited
