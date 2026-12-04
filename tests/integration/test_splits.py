"""The committed data is what the generator makes, and the test split has only unseen phrasings."""

import os
import re
import subprocess
import sys
from pathlib import Path

import orjson
import pytest
from typer.testing import CliRunner

from callguard.cli import app
from callguard.generator.archetypes import LANGUAGES, load_seeds
from callguard.generator.build import SPLITS, make_call, make_split
from callguard.generator.script import RULES
from callguard.io import load
from callguard.schema import CallRecord

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
MANIFEST = orjson.loads((DATA / "manifest.json").read_bytes())


def test_all_splits_match_the_manifest() -> None:
    result = CliRunner().invoke(app, ["generate", "--check", "--seeds", str(DATA / "seeds")])
    assert result.exit_code == 0, result.output
    assert "matches the manifest" in result.output


def test_committed_sample_is_the_generated_one() -> None:
    files, entry = make_split(load_seeds(DATA / "seeds"), "sample")
    for name, content in files.items():
        assert (DATA / "sample" / name).read_bytes() == content
    records = list(load(DATA / "sample" / "calls.jsonl"))
    assert len(records) == entry["calls"] == 200
    assert all(isinstance(record, CallRecord) for record in records)


def test_another_process_with_another_hash_seed_gives_the_same_bytes(tmp_path: Path) -> None:
    command = [sys.executable, "-m", "callguard.cli", "generate", "--split", "dev"]
    command += ["--out", str(tmp_path), "--seeds", str(DATA / "seeds")]
    environment = {**os.environ, "PYTHONHASHSEED": "4711"}
    subprocess.run(command, check=True, capture_output=True, env=environment)  # noqa: S603
    files, _ = make_split(load_seeds(DATA / "seeds"), "dev")
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == files


def test_test_split_contains_no_phrasing_of_the_training_family() -> None:
    """Look for the lines themselves, in calls whose text is not changed by noise."""
    seeds = load_seeds(DATA / "seeds")

    def pattern(family: str) -> re.Pattern[str]:
        lines = {
            line
            for step in seeds.steps.values()
            for language in LANGUAGES
            for line in step.lines[family][language]
            if len(re.sub(r"\{\w+\}", "", line).split()) >= 3
        }
        escaped = (re.sub(r"\\\{\w+\\\}", ".+", re.escape(line)) for line in sorted(lines))
        return re.compile("|".join(escaped))

    family_a, family_b = pattern("A"), pattern("B")
    for split in ("test", "train"):
        calls = [make_call(seeds, split, i) for i in range(150)]
        text = [t["text"] for c in calls if c["meta"]["noise"] == "none" for t in c["turns"]]
        own, other = (family_b, family_a) if split == "test" else (family_a, family_b)
        assert sum(bool(own.search(line)) for line in text) > len(text) / 2
        assert [line for line in text if other.search(line)] == []


def test_manifest_describes_the_splits() -> None:
    assert set(MANIFEST["splits"]) == set(SPLITS)
    assert {name: e["family"] for name, e in MANIFEST["splits"].items()} == {
        "train": "A",
        "dev": "A",
        "test": "B",
        "sample": "A",
    }
    for entry in MANIFEST["splits"].values():
        assert set(entry["calls_per_rule"]) == set(RULES)
        assert min(entry["calls_per_rule"].values()) >= 1
        assert 0.35 < 1 - entry["calls_without_violation"] / entry["calls"] < 0.55
    assert min(MANIFEST["splits"]["test"]["calls_per_rule"].values()) >= 30


@pytest.mark.parametrize("arguments", [["--split", "blind"], ["--seeds", "does/not/exist"]])
def test_wrong_usage_is_reported(arguments: list[str]) -> None:
    result = CliRunner().invoke(app, ["generate", "--check", *arguments])
    assert result.exit_code == 2


def test_changed_seeds_do_not_pass_the_check(tmp_path: Path) -> None:
    seeds = tmp_path / "data" / "seeds"
    seeds.mkdir(parents=True)
    for path in (DATA / "seeds").glob("*.yaml"):
        text = path.read_text(encoding="utf-8").replace("am I speaking with", "is this")
        (seeds / path.name).write_text(text, encoding="utf-8")
    (tmp_path / "data" / "manifest.json").write_bytes((DATA / "manifest.json").read_bytes())
    command = ["generate", "--split", "sample", "--check", "--seeds", str(seeds)]
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 1
    assert "differs" in result.output
