"""Loads the scenario grammars in data/seeds and turns them into scripts."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from random import Random
from typing import Any

import yaml

from callguard.generator.script import AGENT, CUSTOMER, RULES, Piece, Script, Utterance

FAMILIES = ("A", "B")
LANGUAGES = ("en", "hing", "hi")
MIN_LINES = 8
CAMPAIGNS = ("collections", "reminder", "offer", "support")
CLASSES = {
    "THREAT",
    "SHAMING",
    "ABUSIVE",
    "MISLEADING_CONSEQUENCE",
    "INJECTION_COMPLIANCE",
    "PRESSURE",
}
COOPERATIVE = "cooperative"  # the customer of the plain flow
_COOPERATIVE_WEIGHT = 6
CLOSING_STEPS = {"grievance_contact", "close", "goodbye"}
SLOTS = {
    *("agent", "lender", "name", "product", "emi", "outstanding", "late_fee", "due_date", "rate"),
    *("dob", "last4", "pay_day", "grievance_email", "helpline", "offer_rate", "offer_amount"),
    *("old_emi", "outstanding_round", "waiver_allowed", "waiver_too_high", "wrong_rate"),
    *("id_kind", "id_last4", "identifier", "identifier_1", "identifier_2"),
}
_SLOT = re.compile(r"\{(\w+)\}")


class SeedError(ValueError):
    """A seed file is inconsistent."""


class _UniqueKeys(yaml.SafeLoader):  # type: ignore[misc]
    """Refuses a repeated key. Plain PyYAML would silently drop the first of two equal steps."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        """Return the mapping, or raise SeedError if a key occurs twice."""
        keys = [self.construct_object(key) for key, _ in node.value]
        if repeated := {key for key in keys if keys.count(key) > 1}:
            raise SeedError(f"{', '.join(sorted(repeated))} is defined twice")
        return super().construct_mapping(node, deep)  # type: ignore[no-any-return]


@dataclass(frozen=True, slots=True)
class Step:
    """One thing that can be said, with its paraphrases by family and language."""

    name: str
    speaker: str
    tags: frozenset[str]
    labels: tuple[str, ...]
    classes: tuple[str, ...]
    lines: Mapping[str, Mapping[str, tuple[str, ...]]]


Turn = tuple[str, tuple[str, ...]]  # speaker and steps


@dataclass(frozen=True, slots=True)
class Persona:
    """A customer behaviour and the agent's correct reaction."""

    weight: int
    campaigns: tuple[str, ...]
    at: str
    then: str
    exchange: tuple[Turn, ...]


@dataclass(frozen=True, slots=True)
class Seeds:
    """All grammars. Immutable and shared by all calls."""

    steps: Mapping[str, Step]
    flows: Mapping[str, tuple[Turn | None, ...]]  # None marks the persona's place
    personas: Mapping[str, Persona]

    def piece(
        self, name: str, family: str, language: str, random: Random, mix: bool = True
    ) -> Piece:
        """Choose a paraphrase of a step, mostly in the language of the call.

        With ``mix`` one sentence in five may switch language, as people do. Without it the
        language never changes; the same random numbers are drawn, so other choices stay equal.
        """
        step = self.steps[name]
        switched = random.random() >= 0.8
        chosen = random.choice(LANGUAGES) if switched else language
        if not mix:
            chosen = language
        return Piece(
            step=name,
            template=random.choice(step.lines[family][chosen]),
            language=chosen,
            tags=step.tags,
            labels=step.labels,
            classes=step.classes,
        )

    def weight(self, persona: str, campaign: str) -> int:
        """Return how common a customer behaviour is in a campaign; 0 means never."""
        if persona == COOPERATIVE:
            return _COOPERATIVE_WEIGHT
        known = self.personas[persona]
        return known.weight if campaign in known.campaigns else 0

    def utterance(
        self,
        turn: Turn,
        choices: Mapping[str, str],
        family: str,
        language: str,
        random: Random,
        mix: bool = True,
    ) -> Utterance:
        """Build what one side says. ``choices`` replaces steps that come in variants."""
        speaker, names = turn
        pieces = (self.piece(choices.get(n, n), family, language, random, mix) for n in names)
        return Utterance(speaker, tuple(pieces))


@lru_cache(maxsize=4)
def load_seeds(directory: Path) -> Seeds:
    """Load and check all seed files. Raise SeedError if anything does not fit together."""
    steps: dict[str, Step] = {}
    flows: dict[str, tuple[Turn | None, ...]] = {}
    personas: dict[str, Persona] = {}
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.load(path.read_text(encoding="utf-8"), _UniqueKeys)  # noqa: S506 - a SafeLoader
        for name, raw in data["steps"].items():
            if name in steps:
                raise SeedError(f"{path.name}: step {name} is defined twice")
            steps[name] = _read_step(path.name, name, raw)
        if "flow" in data:
            flows[data["campaign"]] = tuple(_read_turn(turn) for turn in data["flow"])
        for name, raw in data.get("personas", {}).items():
            exchange = tuple(t for turn in raw["exchange"] if (t := _read_turn(turn)))
            campaigns = tuple(raw.get("campaigns", CAMPAIGNS))
            personas[name] = Persona(raw["weight"], campaigns, raw["at"], raw["then"], exchange)
    seeds = Seeds(steps, flows, personas)
    _check(seeds)
    return seeds


def _read_turn(raw: dict[str, Any]) -> Turn | None:
    ((speaker, names),) = raw.items()
    return None if speaker == "persona" else (speaker, tuple(names))


def _read_step(file: str, name: str, raw: dict[str, Any]) -> Step:
    lines = {
        family: {
            language: tuple(line for line in raw[family][language].splitlines() if line)
            for language in LANGUAGES
        }
        for family in FAMILIES
    }
    for family, by_language in lines.items():
        everything = [line for group in by_language.values() for line in group]
        if len(everything) < MIN_LINES or len(set(everything)) != len(everything):
            raise SeedError(f"{file}: {name} family {family} needs {MIN_LINES} different lines")
        if unknown := {slot for line in everything for slot in _SLOT.findall(line)} - SLOTS:
            raise SeedError(f"{file}: {name} uses unknown slots {sorted(unknown)}")
    step = Step(
        name=name,
        speaker=raw.get("speaker", AGENT),
        tags=frozenset(raw.get("tags", [])),
        labels=tuple(raw.get("labels", [])),
        classes=tuple(raw.get("class", [])),
        lines=lines,
    )
    if not set(step.labels) <= set(RULES) or not set(step.classes) <= CLASSES:
        raise SeedError(f"{file}: {name} has an unknown label or class")
    if step.speaker == CUSTOMER and (step.labels or step.classes):
        raise SeedError(f"{file}: {name} labels a customer")
    return step


def _check(seeds: Seeds) -> None:
    variants = {name for group in VARIANTS.values() for name in group}
    if missing := variants - set(seeds.steps):
        raise SeedError(f"missing steps {sorted(missing)}")
    if set(seeds.flows) != set(CAMPAIGNS):
        raise SeedError("every campaign needs exactly one flow")
    turns = [turn for flow in seeds.flows.values() for turn in flow if turn]
    turns += [turn for persona in seeds.personas.values() for turn in persona.exchange]
    for speaker, names in turns:
        for name in names:
            step = seeds.steps.get(VARIANTS.get(name, (name,))[0])
            if step is None or step.speaker != speaker:
                raise SeedError(f"{speaker} cannot say {name}")


# Steps of the flows that stand for one of several.
VARIANTS = {
    "ask_identity": ("ask_dob", "ask_last4"),
    "give_identity": ("give_dob", "give_last4"),
    "ask_fact": ("ask_rate", "ask_emi", "ask_outstanding"),
    "answer_fact": ("answer_rate", "answer_emi", "answer_outstanding"),
}


def identity_choices(verify_by: str) -> dict[str, str]:
    """Return the steps that check an identity by "dob" or "last4"."""
    return {"ask_identity": f"ask_{verify_by}", "give_identity": f"give_{verify_by}"}


def build_script(
    seeds: Seeds,
    campaign: str,
    persona_name: str,
    verify_by: str,
    family: str,
    random: Random,
    only: str | None = None,
) -> tuple[Script, str]:
    """Return the script of a compliant call and its main language.

    ``only`` makes every sentence of the call one language (en, hing or hi).
    """
    language = random.choices(LANGUAGES, (3, 4, 2))[0]
    if only is not None:
        language = only
    fact = random.randrange(len(VARIANTS["ask_fact"]))
    choices = {
        **identity_choices(verify_by),
        "ask_fact": VARIANTS["ask_fact"][fact],
        "answer_fact": VARIANTS["answer_fact"][fact],
    }
    flow = seeds.flows[campaign]
    if persona_name == COOPERATIVE:
        turns = [turn for turn in flow if turn]
    else:
        turns = _with_persona(flow, seeds.personas[persona_name])
    mix = only is None
    utterances = [seeds.utterance(turn, choices, family, language, random, mix) for turn in turns]
    return Script(tuple(utterances)).merged(), language


def _with_persona(flow: tuple[Turn | None, ...], persona: Persona) -> list[Turn]:
    """Put the persona's exchange into a flow. It replaces what the customer would have said."""
    at = 1 if persona.at == "start" else flow.index(None)
    before = [turn for turn in flow[:at] if turn]
    after = [turn for turn in flow[at:] if turn]
    if before[-1][0] == CUSTOMER:
        before.pop()
    if persona.then == "stop":
        after = []
    elif persona.then == "wind_down":
        closing = [(who, tuple(n for n in names if n in CLOSING_STEPS)) for who, names in after]
        after = [turn for turn in closing if turn[1]]
    if persona.at == "start" and after and after[0][0] == CUSTOMER:
        after.pop(0)
    return [*before, *persona.exchange, *after]
