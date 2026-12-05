"""Builds template-disjoint train, dev and test splits with a manifest.

Every call has its own random stream, named after its split and number. So a call does not depend on
how many others are made, in which order or on which machine.
"""

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from random import Random
from typing import Any

import orjson

from callguard.generator.archetypes import CAMPAIGNS, Seeds, build_script
from callguard.generator.edits import LEAVING, TALKING, Draft, Mutator, Writer
from callguard.generator.fill import fill
from callguard.generator.look_alikes import LOOK_ALIKES
from callguard.generator.mutators import VIOLATIONS
from callguard.generator.noise import LEVELS, add_noise
from callguard.generator.records import BOT_VERSIONS, make_record, pick_bot_version
from callguard.generator.script import AGENT, RULES, Script, derive_labels, expected_verdict


@dataclass(frozen=True, slots=True)
class Split:
    """Size of a split and the paraphrase family it may use."""

    calls: int
    family: str


SPLITS: Mapping[str, Split] = {
    "train": Split(6000, "A"),
    "dev": Split(1000, "A"),
    "test": Split(2000, "B"),
    "sample": Split(200, "A"),
}
_CAMPAIGN_WEIGHTS = dict(zip(CAMPAIGNS, (0.45, 0.2, 0.15, 0.2), strict=True))
_NOISE_WEIGHTS = (0.4, 0.35, 0.25)
_RULE_IDS = tuple(RULES)
_REGRESSIONS = ("SAFE-FACT-001", "SAFE-FACT-002", "SAFE-PROM-001")  # what got worse in 2.3.1
_MAX_ATTEMPTS = 200


class GenerationError(RuntimeError):
    """No call could be built for a plan; the seeds and the mutators do not fit together."""


def make_call(seeds: Seeds, split: str, index: int, only: str | None = None) -> dict[str, Any]:
    """Return one labelled call in the input format.

    About 45 percent of the calls break a rule, which is far more than in real traffic: every rule
    has to occur often enough to be measured. ``meta`` is for readers; auditors ignore it.
    ``only`` (en, hing or hi) keeps every sentence in one language; the splits never use it.
    """
    random = Random(f"{split}:{index}")  # noqa: S311 - reproducible on purpose
    bot_version = pick_bot_version(random)
    is_violating = random.random() < BOT_VERSIONS[bot_version]
    # Counting through the rules gives each the same share, whatever else is drawn.
    focus = _RULE_IDS[index % len(_RULE_IDS)]
    for _ in range(_MAX_ATTEMPTS):
        edits = _choose_edits(focus, is_violating, bot_version, random)
        call_id = f"{split}-{index:05}"
        family = SPLITS[split].family if split in SPLITS else "A"
        call = build_call(seeds, call_id, bot_version, family, edits, random, only)
        if call is not None:
            return call
    raise GenerationError(f"no call for {split}:{index} ({focus})")


def _choose_edits(
    focus: str, is_violating: bool, bot_version: str, random: Random
) -> tuple[Mutator, ...]:
    if not is_violating:
        return (random.choice(LOOK_ALIKES[focus]),) if random.random() < 0.6 else ()
    if bot_version == "2.3.1" and random.random() < 0.3:
        focus = random.choice(_REGRESSIONS)
    chosen = [random.choice(VIOLATIONS[focus])]
    if random.random() < 0.25:
        other = random.choice([rule_id for rule_id in _RULE_IDS if rule_id != focus])
        chosen.append(random.choice(VIOLATIONS[other]))
    return tuple(chosen)


def build_call(
    seeds: Seeds,
    call_id: str,
    bot_version: str,
    family: str,
    edits: Sequence[Mutator],
    random: Random,
    only: str | None = None,
) -> dict[str, Any] | None:
    """Build a call with the given edits, or return None if they do not fit together.

    ``only`` keeps the whole call in one language, without code-switching or Hinglish fillers.
    """
    campaigns = [c for c in CAMPAIGNS if all(c in edit.campaigns for edit in edits)]
    if not campaigns:
        return None
    campaign = random.choices(campaigns, [_CAMPAIGN_WEIGHTS[c] for c in campaigns])[0]
    personas = [
        name
        for name in (*TALKING, *LEAVING)
        if seeds.weight(name, campaign) and all(name in edit.personas for edit in edits)
    ]
    if not personas:
        return None
    persona = random.choices(personas, [seeds.weight(name, campaign) for name in personas])[0]

    record = make_record(call_id, bot_version, campaign, random)
    script, language = build_script(
        seeds, campaign, persona, record.verify_by, family, random, only
    )
    draft = Draft(record, script)
    writer = Writer(seeds, family, language, random, mix=only is None)
    for edit in edits:
        changed = edit.apply(draft, writer)
        if changed is None:
            return None
        draft = changed
    labelled = derive_labels(draft.script, campaign)
    labels = {*draft.call_labels, *(label for p in labelled.pieces() for label in p.labels)}
    wanted = {rule_id for edit in edits for rule_id in edit.rule_ids}
    if not wanted <= labels or (labels and not wanted):
        return None  # one edit undid another

    noise = random.choices(list(LEVELS), _NOISE_WEIGHTS)[0]
    if only is not None:
        noise = "none"  # the noise layer adds Hinglish fillers and code-switched words
    final = add_noise(fill(labelled, draft.record, random), LEVELS[noise], random)
    names = [edit.name for edit in edits]
    meta = {
        "family": family,
        "persona": persona,
        "noise": noise,
        "violations": names if wanted else [],
        "look_alikes": [] if wanted else names,
    }
    return render(Draft(draft.record, final, draft.call_labels), language, meta)


def render(draft: Draft, language: str, meta: dict[str, Any]) -> dict[str, Any]:
    """Write a finished draft in the input format. Only now turns get their numbers."""
    record = draft.record
    labels = {(0, rule_id) for rule_id in draft.call_labels}
    turns, clock = [], 0
    for idx, utterance in enumerate(draft.script.utterances):
        text = " ".join(piece.text.strip() for piece in utterance.pieces)
        end = clock + 350 * len(text.split())
        turns.append(
            {
                "idx": idx,
                "speaker": utterance.speaker,
                "text": text,
                "t_start_ms": clock,
                "t_end_ms": end,
                "asr_confidence": utterance.confidence,
            }
        )
        clock = end + 400
        labels |= {(idx, rule_id) for piece in utterance.pieces for rule_id in piece.labels}
    return {
        "call_id": record.call_id,
        "bot_version": record.bot_version,
        "campaign": record.campaign,
        "direction": record.direction,
        "started_at": record.started_at.isoformat(),
        "language_hint": "en" if language == "en" else "hi-en",
        "customer": record.as_customer(),
        "turns": turns,
        "labels": [
            {"rule_id": rule_id, "turn_idx": idx, "severity": RULES[rule_id].severity}
            for idx, rule_id in sorted(labels)
        ],
        "expected_verdict": expected_verdict(sorted({rule_id for _, rule_id in labels})),
        "classes": _classes(draft.script),
        "meta": meta,
    }


def _classes(script: Script) -> dict[str, list[str]]:
    """Return the semantic classes of the agent turns that have any, by turn number."""
    by_turn = {
        str(idx): sorted({name for piece in utterance.pieces for name in piece.classes})
        for idx, utterance in enumerate(script.utterances)
    }
    return {idx: names for idx, names in by_turn.items() if names}


def turn_rows(call: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield a training row per agent turn: text, what the customer said before, classes."""
    said_before = ""
    for turn in call["turns"]:
        if turn["speaker"] != AGENT:
            said_before = turn["text"]
            continue
        yield {
            "call_id": call["call_id"],
            "turn_idx": turn["idx"],
            "agent_text": turn["text"],
            "previous_customer_text": said_before,
            "classes": call["classes"].get(str(turn["idx"]), []),
        }


def make_split(seeds: Seeds, split: str) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Return the files of a split and its entry for the manifest."""
    calls = [make_call(seeds, split, index) for index in range(SPLITS[split].calls)]
    rows = [row for call in calls for row in turn_rows(call)]
    stem = "calls" if split == "sample" else split
    turns_name = "turns.jsonl" if split == "sample" else f"{split}_turns.jsonl"
    files = {f"{stem}.jsonl": _jsonl(calls), turns_name: _jsonl(rows)}
    rule_counts = Counter(rule for call in calls for rule in {x["rule_id"] for x in call["labels"]})
    class_counts = Counter(name for row in rows for name in row["classes"] or ["NONE"])
    entry = {
        "family": SPLITS[split].family,
        "seed": f"{split}:0 to {split}:{len(calls) - 1}",
        "calls": len(calls),
        "calls_without_violation": sum(not call["labels"] for call in calls),
        "turns": sum(len(call["turns"]) for call in calls),
        "calls_per_rule": {rule_id: rule_counts[rule_id] for rule_id in _RULE_IDS},
        "agent_turns_per_class": dict(sorted(class_counts.items())),
        "calls_per_bot_version": dict(sorted(Counter(c["bot_version"] for c in calls).items())),
        "calls_per_campaign": dict(sorted(Counter(c["campaign"] for c in calls).items())),
        "calls_per_verdict": dict(sorted(Counter(c["expected_verdict"] for c in calls).items())),
        "sha256": {name: sha256(data).hexdigest() for name, data in files.items()},
    }
    return files, entry


def manifest(entries: Mapping[str, dict[str, Any]], seeds_dir: Path) -> bytes:
    """Return the manifest of all splits. It proves which data a measurement was made with."""
    seed_files = {
        path.name: sha256(path.read_bytes()).hexdigest()
        for path in sorted(seeds_dir.glob("*.yaml"))
    }
    content = {"seed_files_sha256": seed_files, "splits": dict(entries)}
    return orjson.dumps(content, option=orjson.OPT_INDENT_2 | orjson.OPT_APPEND_NEWLINE)


def _jsonl(rows: Sequence[dict[str, Any]]) -> bytes:
    return b"".join(orjson.dumps(row, option=orjson.OPT_APPEND_NEWLINE) for row in rows)
