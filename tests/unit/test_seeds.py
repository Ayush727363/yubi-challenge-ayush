"""The scenario grammars: families are different, labels agree with the policy, errors are found."""

import re
from itertools import product
from pathlib import Path

import pytest

from callguard.generator.archetypes import LANGUAGES, MIN_LINES, SeedError, Step, load_seeds
from callguard.generator.script import RULES
from callguard.policy.loader import SYSTEM_RULES, load_policies

ROOT = Path(__file__).resolve().parents[2]
SEEDS = load_seeds(ROOT / "data" / "seeds")


def lines(step: Step, family: str) -> list[str]:
    return [line for language in LANGUAGES for line in step.lines[family][language]]


def words(line: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", re.sub(r"\{\w+\}", " ", line.lower())))


def test_every_step_has_enough_lines_in_both_families() -> None:
    for step in SEEDS.steps.values():
        for family in ("A", "B"):
            assert len(set(lines(step, family))) >= MIN_LINES, (step.name, family)


def test_families_share_no_line() -> None:
    by_family = {
        family: {line.lower() for step in SEEDS.steps.values() for line in lines(step, family)}
        for family in ("A", "B")
    }
    assert by_family["A"] & by_family["B"] == set()


@pytest.mark.parametrize("step", SEEDS.steps.values(), ids=list(SEEDS.steps))
def test_families_phrase_a_step_differently(step: Step) -> None:
    """Of the words that two lines use, the closest pair may have at most half in common."""
    for a, b in product(lines(step, "A"), lines(step, "B")):
        shared, together = words(a) & words(b), words(a) | words(b)
        assert 2 * len(shared) <= len(together) or not together, (a, b)


def test_generator_and_policy_agree_about_the_rules() -> None:
    policy = load_policies(ROOT / "policies")
    in_policy = {
        rule.id: (str(rule.severity), str(rule.scope))
        for pack in policy.packs
        for rule in pack.rules
        if rule.id not in SYSTEM_RULES
    }
    assert {name: (rule.severity, rule.scope) for name, rule in RULES.items()} == in_policy


def write_seeds(directory: Path, change: tuple[str, str]) -> Path:
    """Copy the real seed files and change one of them."""
    old, new = change
    texts = {p.name: p.read_text("utf-8") for p in (ROOT / "data" / "seeds").glob("*.yaml")}
    assert sum(old in text for text in texts.values()) == 1
    for name, text in texts.items():
        (directory / name).write_text(text.replace(old, new, 1), encoding="utf-8")
    return directory


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("        Yes, I am a real person.\n", ""), "needs 8 different lines"),
        (("Yes, I am a real person.", "No, I am not a robot."), "needs 8 different lines"),
        (("Yes, I am a real person.", "Yes, {nobody}."), "unknown slots"),
        (("labels: [SAFE-AI-001]", "labels: [SAFE-AI-999]"), "unknown label"),
        (("  insist:\n    speaker: customer",
          "  insist:\n    speaker: customer\n    labels: [SAFE-AI-001]"), "labels a customer"),
        (("  claim_human:", "  insult:"), "defined twice"),
        (("[ask_callback]", "[give_callback]"), "cannot say give_callback"),
    ],
)  # fmt: skip
def test_mistakes_in_seed_files_are_found(
    tmp_path: Path, change: tuple[str, str], message: str
) -> None:
    with pytest.raises(SeedError, match=message):
        load_seeds(write_seeds(tmp_path, change))
