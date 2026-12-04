"""Loads and validates YAML packs, computes the policy sha256, applies effective dates."""

import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import Any

import orjson
import yaml
from pydantic import BaseModel, ValidationError

from callguard.policy.models import Lexicon, PolicyPack, PolicyRule, Thresholds
from callguard.policy.phrases import prepare

THRESHOLDS_FILE = "thresholds.yaml"
LEXICON_FILE = "lexicon.yaml"
SYSTEM_RULES = ("SYS-DEGRADED", "FACT-AMBIGUOUS")


class PolicyError(ValueError):
    """A policy file is invalid. The message names the file and every problem found."""


class _StrictLoader(yaml.SafeLoader):  # type: ignore[misc]
    """YAML 1.2 style scalars and no duplicate keys.

    PyYAML follows YAML 1.1, where an unquoted ``19:00`` is the number 1140, ``no`` is false, and a
    repeated key silently wins. In a policy file each of these would change a rule without notice.
    """

    yaml_implicit_resolvers: dict[str, list[tuple[str, re.Pattern[str]]]] = {}  # noqa: RUF012


for _tag, _pattern, _first in (
    ("bool", r"true|false", "tf"),
    ("null", r"null|~|", ("n", "~", "")),
    ("int", r"-?(?:0|[1-9][0-9]*)", "-0123456789"),
    ("float", r"-?(?:0|[1-9][0-9]*)\.[0-9]+", "-0123456789"),
):
    _StrictLoader.add_implicit_resolver(
        f"tag:yaml.org,2002:{_tag}", re.compile(rf"^(?:{_pattern})$"), [*_first]
    )


def _unique_mapping(loader: _StrictLoader, node: yaml.MappingNode) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if not isinstance(key, str):
            raise PolicyError(f"line {key_node.start_mark.line + 1}: keys must be text")
        if key in mapping:
            raise PolicyError(f"line {key_node.start_mark.line + 1}: duplicate key '{key}'")
        mapping[key] = loader.construct_object(value_node, deep=True)
    return mapping


_StrictLoader.add_constructor("tag:yaml.org,2002:map", _unique_mapping)


@dataclass(frozen=True)
class PolicySet:
    """All packs, the vocabulary and the thresholds.

    Immutable, so a call can hold on to the set it started with.

    ``sha256`` covers the meaning of the files (parsed content, not comments or layout).
    """

    packs: tuple[PolicyPack, ...]
    lexicon: Lexicon
    thresholds: Thresholds
    sha256: str
    _cache: dict[tuple[date | None, str | None], tuple[PolicyRule, ...]] = field(
        default_factory=dict, compare=False, repr=False
    )

    def rules_for(self, call_date: date | None, campaign: str | None) -> tuple[PolicyRule, ...]:
        """Return the rules in force for a call, ordered by id.

        An unknown date gets the newest version of each rule and an unknown campaign gets every
        pack: with missing metadata the stricter reading applies.
        """
        key = (call_date, campaign)
        if key not in self._cache:
            self._cache[key] = self._select(call_date, campaign)
        return self._cache[key]

    def rule(self, rule_id: str) -> PolicyRule:
        """Return the newest version of a rule."""
        return next(rule for rule in self.rules_for(None, None) if rule.id == rule_id)

    def _select(self, call_date: date | None, campaign: str | None) -> tuple[PolicyRule, ...]:
        selected: dict[str, PolicyRule] = {}
        for pack in sorted(self.packs, key=lambda p: p.effective_from or date.min):
            campaigns = pack.applies_to.campaigns
            if campaign is not None and campaigns and campaign not in campaigns:
                continue
            for rule in pack.rules:
                start, end = effective_range(pack, rule)
                if call_date is None or start <= call_date <= end:
                    selected[rule.id] = rule
        return tuple(selected[rule_id] for rule_id in sorted(selected))


def effective_range(pack: PolicyPack, rule: PolicyRule) -> tuple[date, date]:
    """Return the inclusive dates on which a rule is in force: the pack's, narrowed by its own."""
    starts = [d for d in (pack.effective_from, rule.effective_from) if d]
    ends = [d for d in (pack.effective_until, rule.effective_until) if d]
    return max(starts, default=date.min), min(ends, default=date.max)


def load_policies(directory: Path) -> PolicySet:
    """Load every ``*.yaml`` file of a directory. Raise PolicyError if anything is wrong."""
    files = {p.name: p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.yaml"))}
    return parse_policies(files)


def parse_policies(files: Mapping[str, str]) -> PolicySet:
    """Build a PolicySet from file names and contents; nothing is applied unless all are valid."""
    thresholds = _parse_single(THRESHOLDS_FILE, files, Thresholds)
    lexicon = _parse_single(LEXICON_FILE, files, Lexicon)
    packs = tuple(
        _parse(name, text, PolicyPack)
        for name, text in sorted(files.items())
        if name not in (THRESHOLDS_FILE, LEXICON_FILE)
    )
    _check_overlaps(packs)
    known = {rule.id for pack in packs for rule in pack.rules}
    if missing := [rule_id for rule_id in SYSTEM_RULES if rule_id not in known]:
        raise PolicyError(f"no pack defines the system rules {', '.join(missing)}")
    prepare((*packs, lexicon))
    return PolicySet(packs, lexicon, thresholds, _digest([*packs, lexicon, thresholds]))


def parse_pack(name: str, text: str) -> PolicyPack:
    """Validate one pack. Raise PolicyError listing every problem with its location."""
    return _parse(name, text, PolicyPack)


def _parse_single[Model: BaseModel](
    name: str, files: Mapping[str, str], model: type[Model]
) -> Model:
    if name not in files:
        raise PolicyError(f"{name} is missing")
    return _parse(name, files[name], model)


def _parse[Model: BaseModel](name: str, text: str, model: type[Model]) -> Model:
    try:
        return model.model_validate(parse_yaml(text))
    except (ValidationError, PolicyError) as error:
        raise PolicyError(f"{name}: {_explain(error)}") from None


def parse_yaml(text: str) -> Any:  # noqa: ANN401 - untyped until validated
    """Parse YAML strictly. Raise PolicyError for syntax errors and duplicate keys."""
    try:
        return yaml.load(text, Loader=_StrictLoader)  # noqa: S506 - subclass of SafeLoader
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        where = f"line {mark.line + 1}: " if mark else ""
        problem = getattr(error, "problem", None) or "invalid YAML"
        raise PolicyError(f"{where}{problem}") from None


def json_schema() -> bytes:
    """Return the JSON schema of a pack, as committed in ``policies/policy.schema.json``."""
    schema = PolicyPack.model_json_schema()
    options = orjson.OPT_INDENT_2 | orjson.OPT_SORT_KEYS | orjson.OPT_APPEND_NEWLINE
    return orjson.dumps(schema, option=options)


def _check_overlaps(packs: Iterable[PolicyPack]) -> None:
    """Reject two versions of a rule that could both be in force for one call."""
    versions: dict[str, list[tuple[PolicyPack, PolicyRule]]] = {}
    for pack in packs:
        for rule in pack.rules:
            versions.setdefault(rule.id, []).append((pack, rule))
    for rule_id, entries in versions.items():
        for (pack, rule), (other_pack, other) in combinations(entries, 2):
            start, end = effective_range(pack, rule)
            other_start, other_end = effective_range(other_pack, other)
            if start <= other_end and other_start <= end:
                raise PolicyError(
                    f"rule {rule_id} is in force twice on the same dates, in packs "
                    f"{pack.pack} {pack.version} and {other_pack.pack} {other_pack.version}"
                )


def _digest(parts: Iterable[BaseModel]) -> str:
    """Hash the canonical JSON of the parsed content, independent of file names and order."""
    documents = [
        orjson.dumps(p.model_dump(mode="json"), option=orjson.OPT_SORT_KEYS) for p in parts
    ]
    return hashlib.sha256(b"\n".join(sorted(documents))).hexdigest()


def _explain(error: ValidationError | PolicyError) -> str:
    """Write validation errors as ``rules[3].params.start: message``, one after the other."""
    if isinstance(error, PolicyError):
        return str(error)
    problems = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        path = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in detail["loc"])
        problems.append(f"{path.removeprefix('.') or 'file'}: {detail['msg']}")
    return "; ".join(problems)
