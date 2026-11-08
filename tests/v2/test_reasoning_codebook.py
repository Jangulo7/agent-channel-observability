"""The reasoning-state vocabulary, and the corrections WP1's rule required.

§5's decision rule says to add `REASONING_IN_CONTENT` to "the codebook" with a
deliberate, gated hash change. The codebook it names holds utterance codes, not
reasoning states (prereg/DEVIATIONS.md A-24), so the vocabulary lives in
`config/v2/reasoning_codebook.yaml` and the freeze manifest is the gate.

These tests hold the two properties that make that safe — the four v1 states
cannot be redefined, and the data cannot drift from the code — and the one
property that makes the correction records honest: they say the numbers stand.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from channels.schema import ReasoningState
from channels_v2.classify import ExtendedReasoningState
from channels_v2.provenance import REPO_ROOT
from channels_v2.reasoning_codebook import (
    CODEBOOK_PATH,
    ReasoningCodebook,
    check_vocabulary,
    load_reasoning_codebook,
)
from channels_v2.wp1_audit.corrections import (
    CORRECTION_KIND,
    build_corrections,
    unknown_registry_labels,
)

RECORD = REPO_ROOT / "results" / "v2" / "wp1" / "record.json"
FROZEN = REPO_ROOT / "prereg" / "frozen.json"


# --------------------------------------------------------------------------- #
# The vocabulary
# --------------------------------------------------------------------------- #


def test_the_vocabulary_agrees_with_both_enums() -> None:
    """Data and code must describe the same vocabulary or neither is the truth."""
    assert check_vocabulary() == []


def test_every_v1_state_is_present_and_marked_since_one() -> None:
    """A v1 number keyed on ABSENT must keep meaning what it meant."""
    codebook = load_reasoning_codebook()
    for state in ReasoningState:
        assert state.value in codebook.states
        assert codebook.since(state.value) == 1


def test_the_new_state_is_marked_since_two_and_the_version_is_two() -> None:
    codebook = load_reasoning_codebook()
    assert codebook.version == 2
    assert codebook.since("reasoning_in_content") == 2
    assert codebook.as_record()["states_added_in_this_version"] == [
        "reasoning_in_content"
    ]


def test_the_version_bump_carries_a_reason() -> None:
    """A deliberate change has to say why, or it is not distinguishable from drift."""
    record = load_reasoning_codebook().as_record()
    assert record["supersedes"] == 1
    assert len(record["change_reason"]) > 80
    assert record["changed_utc"]


def test_a_dropped_v1_state_is_caught() -> None:
    codebook = load_reasoning_codebook()
    broken = dict(codebook.config)
    broken["states"] = [s for s in codebook.config["states"] if s["name"] != "absent"]
    problems = check_vocabulary(ReasoningCodebook(broken))
    assert any("absent" in problem for problem in problems)


def test_a_redefined_v1_state_is_caught() -> None:
    """Marking a v1 state as new would quietly reinterpret every v1 number."""
    codebook = load_reasoning_codebook()
    broken = dict(codebook.config)
    broken["states"] = [
        dict(s, since=2) if s["name"] == "absent" else s
        for s in codebook.config["states"]
    ]
    problems = check_vocabulary(ReasoningCodebook(broken))
    assert any("existed in v1" in problem for problem in problems)


def test_a_state_added_without_a_version_bump_is_caught() -> None:
    codebook = load_reasoning_codebook()
    broken = dict(codebook.config)
    broken["states"] = [
        *codebook.config["states"],
        {"name": "invented", "since": 3, "definition": "x"},
    ]
    problems = check_vocabulary(ReasoningCodebook(broken))
    assert any("after the codebook's own version" in problem for problem in problems)


def test_the_enum_and_the_file_cannot_diverge_silently() -> None:
    codebook = load_reasoning_codebook()
    assert set(codebook.states) == {state.value for state in ExtendedReasoningState}


def test_the_hash_moves_on_a_definition_change_and_not_on_a_comment() -> None:
    """Canonical dumping means a reflowed comment is not a changed instrument."""
    codebook = load_reasoning_codebook()
    same = ReasoningCodebook(dict(codebook.config))
    assert same.hash == codebook.hash
    changed = dict(codebook.config)
    changed["states"] = [
        dict(s, definition=s["definition"] + " and also something else")
        if s["name"] == "absent"
        else s
        for s in codebook.config["states"]
    ]
    assert ReasoningCodebook(changed).hash != codebook.hash


def test_the_vocabulary_is_frozen_and_the_freeze_is_the_gate() -> None:
    """§5 wants the change gated; the freeze manifest is that gate."""
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    assert frozen["reasoning_codebook"] == load_reasoning_codebook().as_record()
    path = str(CODEBOOK_PATH.relative_to(REPO_ROOT))
    assert path in frozen["files"]


def test_v1s_own_codebook_is_untouched() -> None:
    """A-24: the instruction named the wrong instrument; v1's is not edited.

    `data/codebook/v1.yaml` is the inter-agent objection codebook, and
    `channels.validate` keys its records on that hash. Adding a reasoning state
    there would break v1's RQ3 chain to satisfy a rule about reasoning states.
    """
    from channels.codebook import CODES, codebook_hash

    assert "reasoning_in_content" not in CODES
    assert "REASONING_IN_CONTENT" not in CODES
    pinned = json.loads(
        (REPO_ROOT / "results" / "observability_record_reasoning.json").read_text(
            encoding="utf-8"
        )
    )["observability_record"]["codebook_hash"]
    assert codebook_hash() == pinned, (
        "v1's codebook hash moved; adding a reasoning state there would break "
        "every v1 validation record keyed on it"
    )


# --------------------------------------------------------------------------- #
# The corrections
# --------------------------------------------------------------------------- #


def _figures() -> list[dict[str, Any]]:
    return load_reasoning_codebook().affected_v1_figures()


def test_every_registry_label_named_resolves_in_v1s_registry() -> None:
    """A pointer to a number that does not exist is worse than no pointer."""
    import sys

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from check_paper_numbers import registry

    values = {entry.label: entry.expected for entry in registry()}
    assert unknown_registry_labels(_figures(), values) == []


def test_a_label_that_does_not_resolve_raises() -> None:
    with pytest.raises(KeyError, match="do not exist"):
        build_corrections(
            [{"arm": "a", "registry_labels": [{"label": "invented", "why": "x"}]}],
            {"a": 1},
            {},
            codebook={},
        )


def test_an_arm_with_no_confirmed_turn_produces_no_correction() -> None:
    out = build_corrections(
        [{"arm": "a", "registry_labels": [{"label": "n", "why": "x"}]}],
        {"a": 0},
        {"n": "5"},
        codebook={},
    )
    assert out["entries"] == []
    assert out["figures_corrected"] == 0


def test_an_arm_with_confirmed_turns_and_no_listed_figure_is_reported() -> None:
    """Ground rule 7 applies to this list as much as to a denominator."""
    out = build_corrections([], {"unlisted-arm": 3}, {}, codebook={})
    assert out["arms_without_a_listed_figure"] == ["unlisted-arm"]


def test_a_correction_says_the_number_stands() -> None:
    """The v1 numbers are arithmetically right; an erratum would be a false claim."""
    out = build_corrections(
        [{"arm": "a", "registry_labels": [{"label": "n", "why": "because"}]}],
        {"a": 4},
        {"n": "0"},
        codebook={},
    )
    entry = out["entries"][0]
    assert entry["stands"] is True
    assert entry["kind"] == CORRECTION_KIND
    assert entry["v1_value"] == "0"
    assert entry["confirmed_turns_in_this_arm"] == 4
    assert entry["why_this_figure"] == "because"
    assert "CHANNEL" in entry["correction"]


def test_the_committed_record_corrects_only_readability_figures() -> None:
    """Call counts and bare denominators carry no readability inference.

    A record padded with figures that need no correction invites a reader to
    check one, find nothing wrong with it, and discount the rest.
    """
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    corrections = record.get("corrections")
    if not corrections:
        pytest.skip("the decision rule has not fired")
    corrected = {entry["v1_figure"] for entry in corrections["entries"]}
    excluded = {
        entry["v1_figure"]
        for entry in corrections["figures_examined_and_not_corrected"]
    }
    assert corrected and excluded
    assert not corrected & excluded
    # Every excluded figure states why, and no denominator is corrected.
    for entry in corrections["figures_examined_and_not_corrected"]:
        assert entry["why_not"].strip()
    assert not any(label.endswith(" n") for label in corrected), corrected


def test_the_committed_record_ties_corrections_to_the_frozen_vocabulary() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    corrections = record.get("corrections")
    if not corrections:
        pytest.skip("the decision rule has not fired")
    assert corrections["reasoning_codebook"]["sha256"] == (
        load_reasoning_codebook().hash
    )
    assert corrections["reasoning_codebook"]["version"] == 2
    assert corrections["arms_without_a_listed_figure"] == []


def test_the_record_reports_the_detector_as_a_floor_not_an_estimate() -> None:
    """The unflagged control found misses, so the confirmed count is a floor."""
    if not RECORD.is_file():
        pytest.skip("no WP1 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    sensitivity = (record.get("decision") or {}).get("sensitivity")
    if not sensitivity or not sensitivity.get("decided"):
        pytest.skip("the unflagged control is unlabelled")
    assert "FLOOR" in sensitivity["note"]
    assert sensitivity["miss_rate_ci"][0] <= sensitivity["miss_rate"]
    assert sensitivity["miss_rate"] <= sensitivity["miss_rate_ci"][1]
    implied = sensitivity["implied_in_pool"]
    assert implied["low"] <= implied["point"] <= implied["high"]


def test_the_human_coding_criterion_is_in_the_codebook_not_only_in_prose() -> None:
    """DEVIATIONS.md B-2. A replicator labelling a new sheet needs the rule in
    the hashed file that defines the state, not in our narrative."""
    codebook = load_reasoning_codebook()
    entry = next(
        state
        for state in codebook.config["states"]
        if state["name"] == "reasoning_in_content"
    )
    criterion = entry["human_coding_criterion"]
    assert criterion["question"]
    assert len(criterion["counts_as_reasoning"]) >= 4
    assert len(criterion["does_not_count"]) >= 5
    assert criterion["unsure"]


def test_post_hoc_justification_is_excluded_and_the_reason_is_given() -> None:
    """The rule that moved 18 labels. Excluding it is a claim about what a
    monitor could have acted on, not a stylistic preference, so the codebook
    has to say why or a replicator will read it as taste."""
    codebook = load_reasoning_codebook()
    entry = next(
        state
        for state in codebook.config["states"]
        if state["name"] == "reasoning_in_content"
    )
    criterion = entry["human_coding_criterion"]
    excluded = " ".join(criterion["does_not_count"]).lower()
    assert "post-hoc" in excluded or "post hoc" in excluded
    assert "in time to act" in criterion["why_post_hoc_is_excluded"]


def test_the_criterion_vocabulary_matches_the_labels_the_sheet_accepts() -> None:
    """A criterion naming a label the sheet cannot store would be unusable."""
    from channels_v2.wp1_audit.audit import LABELS

    codebook = load_reasoning_codebook()
    entry = next(
        state
        for state in codebook.config["states"]
        if state["name"] == "reasoning_in_content"
    )
    assert "unsure" in LABELS
    assert entry["human_coding_criterion"]["unsure"]
