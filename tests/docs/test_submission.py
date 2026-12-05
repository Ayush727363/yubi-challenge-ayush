"""SUBMISSION.md: at most 800 words, eight sections in order, every number traceable to a run."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import orjson

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
SECTIONS = [
    "1. Problem Definition",
    "2. Solution Approach",
    "3. User Interface Design",
    "4. System Architecture & Technical Approach",
    "5. Invariants, Concurrency & Edge Conditions",
    "6. Empirical Benchmarks & Performance Metrics",
    "7. Trade-Off Analysis & Scalability Limits",
    "8. AI Assistance Audit Log",
]
# Numbers that are design choices or problem facts, not measurements, with where they come from.
CONSTANTS = {
    "4",
    "100,000",
    "1",
    "2",
    "3",
    "5",
    "6",
    "7",
    "8",  # section numbers, list items
    "200",  # sample calls in the policy lab (data/sample)
    "0.61",
    "0.05",  # thresholds, policies/thresholds.yaml
    "0.01",
    "0.5",
    # and 2 %, listed above: fact tolerances, policies/core_safety.yaml
    "0.95",  # block precision target and CRITICAL weight
    "18",
    "11",
    "45",
    "135",
    "1,350",
    "10",  # load model, SPEC section 1
    "12",
    "28",  # AIA-21: 12 MB matrix, 28 test workers
    "140",
    "14",  # invariant tests passed (report), invariants I1-I14
    "3.12",  # Python version
    "120",
    "2,000",  # split sizes (report: calls)
    "300",  # MiniLM latency per turn, models/semantic_v1/ablation.json (rounded)
    "46,740",  # buckets with weights in m1_linear.npz (AIA-21)
    "100",  # concurrent calls in the live simulation (report: streaming.concurrency)
    "14700",  # CPU model name
    "5.5",  # Claude Opus 5.5, the model name
    "Twenty-eight",
    "23",  # roll number 23BCE1539
}


def leaves(value: Any) -> Iterator[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        yield float(value)
    elif isinstance(value, dict):
        for item in value.values():
            yield from leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from leaves(item)


def renderings(value: float) -> set[str]:
    forms = {f"{value:.0f}", f"{value:,.0f}", f"{value:.1f}", f"{value:.2f}", f"{value:.3f}"}
    if 0 <= value <= 1:
        forms |= {f"{100 * value:.1f}", f"{100 * value:.0f}"}
    return forms


def known_numbers() -> set[str]:
    """Only the fields SUBMISSION may quote, so an invented number cannot match by chance."""
    results = ROOT / "docs" / "results"
    report = orjson.loads((results / "report_20261205T075934Z.json").read_bytes())
    sections = report["sections"]
    ablation = orjson.loads((ROOT / "models" / "semantic_v1" / "ablation.json").read_bytes())
    quoted: list[Any] = [
        *(
            {key: sections["detection"][split][key] for key in DETECTION}
            for split in ("test", "blind")
        ),
        sections["performance"]["latency_one_core"]["per_turn_ms"],
        sections["performance"]["throughput"],
        sections["performance"]["headroom"],
        sections["performance"]["streaming"]["decision_ms"],
        sections["invariants"],
        {"cpus": report["environment"]["cpu_count"], "ram": report["environment"]["ram_gb"]},
        {name: [m["dev_macro_f1"], m["test_macro_f1"]] for name, m in ablation["models"].items()},
        orjson.loads((results / "timing.json").read_bytes()),
    ]
    found: set[str] = set()
    for value in leaves(quoted):
        found |= renderings(value)
    return found


DETECTION = (
    "critical_miss_rate",
    "false_block_rate_clean",
    "review_rate_clean",
    "review_load_per_day",
    "verdict_accuracy",
)


def test_word_limit() -> None:
    assert len(TEXT.split()) <= 800


def test_title_placeholders_and_sections_in_order() -> None:
    assert TEXT.startswith("# Problem 4 – AI Voice Agent Safety & Invariant Verification\n")
    for field in (
        "**Candidate Name:**",
        "**Institution & Roll Identifier:**",
        "**GitHub Repository Link:**",
        "**Target Commit Hash:**",
    ):
        assert field in TEXT  # header fields of the PDF template
    headings = re.findall(r"^## (.+)$", TEXT, flags=re.MULTILINE)
    assert headings == SECTIONS


def test_every_number_comes_from_a_run_or_is_a_stated_constant() -> None:
    body = re.sub(r"`[^`]*`", "", TEXT)  # commands, file names, run ids
    body = re.sub(r"\b(?:AIA|I)-?\d+\b|\bI\d+\b|\bM\d\b|20261205T\d+Z|\b[0-9a-f]{7}\b", "", body)
    known = known_numbers()
    numbers = re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?", body)
    unknown = sorted({n for n in numbers if n not in known and n not in CONSTANTS})
    assert unknown == []


def test_reference_run_is_the_committed_snapshot() -> None:
    snapshot = orjson.loads(
        (ROOT / "docs" / "results" / "report_20261205T075934Z.json").read_bytes()
    )
    assert snapshot["run_id"] in TEXT
    assert snapshot["status"] == "complete"
    assert snapshot["environment"]["git_sha"][:7] in TEXT
