"""I10: every verdict names the policy, model and engine that produced it."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from callguard import __version__
from callguard.engine.auditor import audit_call
from callguard.policy.loader import parse_policies
from callguard.schema import CallRecord
from callguard.semantic.lexicon import LexiconModel
from support.calls import calls
from support.fixtures import POLICIES, ROOT

pytestmark = pytest.mark.invariants

FILES = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "policies").glob("*.yaml")}
# One change of meaning per policy file.
CHANGES = {
    "core_safety.yaml": ("join_agent_turns: 4", "join_agent_turns: 3"),
    "lexicon.yaml": ("hathkadi, ", ""),
    "rbi_recovery.yaml": ('end: "19:00"', 'end: "18:00"'),
    "rbi_recovery_2022.yaml": ('end: "19:00"', 'end: "18:00"'),
    "thresholds.yaml": ("LOW: 0.05", "LOW: 0.06"),
}
EDITED = {
    name: parse_policies(FILES | {name: FILES[name].replace(old, new)})
    for name, (old, new) in CHANGES.items()
}


class OtherModel(LexiconModel):
    """The same vocabulary under another name."""

    sha = "other"


@given(calls(), st.sampled_from([POLICIES, *EDITED.values()]), st.booleans())
def test_verdict_names_its_versions(call: CallRecord, policy, other_model) -> None:  # noqa: ANN001
    model = OtherModel(policy.lexicon) if other_model else None

    verdict = audit_call(call, policy, model=model)

    assert verdict.policy_pack_sha == policy.sha256
    assert verdict.model_sha == ("other" if other_model else "lexicon")
    assert verdict.engine_version == __version__


def test_every_policy_file_is_part_of_the_version() -> None:
    assert set(CHANGES) == set(FILES)
    assert all(old in FILES[name] for name, (old, _) in CHANGES.items())

    shas = [POLICIES.sha256, *(policy.sha256 for policy in EDITED.values())]

    assert len(set(shas)) == len(shas)
