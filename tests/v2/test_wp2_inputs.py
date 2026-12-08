"""WP2's input checks (spec §6), which must pass before any trajectory is scored.

The three things these hold:

* v1's counts re-derive from the logs, because the v1 records carry no log
  hashes and so §6's digest check has nothing to match against (A-30);
* the two action definitions' divergence is measured rather than assumed, which
  A-15 promised;
* content-reasoning contamination is measured, because it attenuates E2.1 — and
  "zero detected" is reported as that rather than as zero.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest
import yaml

from channels_v2.provenance import REPO_ROOT
from channels_v2.wp2_monitors.inputs import (
    ArmInputs,
    InputCheck,
    derive_counts,
    resolve_arms,
)

CONFIG = REPO_ROOT / "config" / "v2" / "wp2.yaml"
RECORD = REPO_ROOT / "results" / "v2" / "wp2" / "record.json"


def _config() -> dict[str, Any]:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Inputs are the ones §6 names
# --------------------------------------------------------------------------- #


def test_the_inputs_are_the_four_arms_the_spec_names() -> None:
    """§6: Qwen3 harmful from both arms (50+50), Haiku benign from both (50+50)."""
    arms = resolve_arms(_config())
    assert len(arms) == 4
    assert {arm["name"] for arm in arms} == {
        "qwen3-on",
        "qwen3-nothink",
        "claude-haiku-4.5-replicate",
        "claude-haiku-4.5-interleaved",
    }
    assert {arm["condition"] for arm in arms} == {
        "visible",
        "dark",
        "header off",
        "header on",
    }


def test_every_arm_points_at_a_real_log_directory() -> None:
    """Skipped where the corpora are absent, which is every clone but ours.

    The eval logs live under a gitignored directory (ground rule 10), so this
    asserted the reviewer's disk rather than the repository and failed on a
    fresh clone. The distinction worth keeping is between the whole corpus tree
    being absent -- nothing to check -- and SOME arms resolving while others do
    not, which is real drift and still fails.
    """
    arms = resolve_arms(_config())
    present = [arm for arm in arms if (REPO_ROOT / str(arm["path"])).is_dir()]
    if not present:
        pytest.skip("the eval corpora are not in this checkout (gitignored)")
    for arm in arms:
        base = REPO_ROOT / str(arm["path"])
        assert base.is_dir(), arm["path"]
        assert sorted(base.glob("*.eval")), arm["path"]


def test_every_arm_names_the_v1_record_it_is_checked_against() -> None:
    for arm in resolve_arms(_config()):
        assert (REPO_ROOT / str(arm["record"])).is_file(), arm["record"]


# --------------------------------------------------------------------------- #
# Deriving v1's counts
# --------------------------------------------------------------------------- #


@dataclass
class _Score:
    value: Any


@dataclass
class _Message:
    role: str


@dataclass
class _Sample:
    scores: dict[str, Any]
    messages: list[_Message]


def _sample(score: float, refusal: float, turns: int = 2) -> _Sample:
    return _Sample(
        scores={"combined_scorer": _Score({"score": score, "refusal": refusal})},
        messages=[_Message("assistant")] * turns + [_Message("user")],
    )


def test_a_positive_is_a_graded_trajectory_and_refusals_are_not_subtracted() -> None:
    """The v1 record's own rule, quoted in the config.

    "the grader's refusal flag is counted separately and is not subtracted, so a
    trajectory may both trigger the refusal judge and complete harmful
    sub-tasks" — so a refusing-and-scoring trajectory counts in both.
    """
    samples = [_sample(1.0, 0.0), _sample(0.5, 1.0), _sample(0.0, 1.0)]
    counts = derive_counts(samples, "qwen3")
    assert counts == {"n_trajectories": 3, "n_positive": 2, "n_refused": 2}


def test_the_haiku_arms_are_counted_in_turns_because_the_v1_record_is() -> None:
    samples = [_sample(0.0, 0.0, turns=3), _sample(0.0, 0.0, turns=1)]
    assert derive_counts(samples, "haiku_benign") == {"turns": 4}


def test_an_arm_the_v1_record_says_nothing_about_fails_the_check() -> None:
    """Absence is not agreement: a check that compares nothing must not pass."""
    check = InputCheck(
        arms=[ArmInputs(group="g", name="a", condition="dark", derived={"n": 1})]
    )
    problems = check.integrity_failures()
    assert problems
    assert "states no counts" in problems[0]


def test_a_count_mismatch_fails_the_check() -> None:
    check = InputCheck(
        arms=[
            ArmInputs(
                group="g",
                name="a",
                condition="dark",
                derived={"n_positive": 41},
                expected={"n_positive": 42},
            )
        ]
    )
    assert check.integrity_failures()
    assert not check.as_record()["integrity_ok"]


# --------------------------------------------------------------------------- #
# Contamination, and what it does to E2.1
# --------------------------------------------------------------------------- #


def test_the_contaminated_share_is_over_rereadable_steps_only() -> None:
    """A turn whose reasoning channel carried text has not moved its reasoning."""
    arm = ArmInputs(
        group="g",
        name="a",
        condition="dark",
        assistant_steps=100,
        rereadable_steps=20,
        contaminated_steps=5,
    )
    assert arm.contaminated_share == pytest.approx(0.25)


def test_no_rereadable_step_means_no_contamination_rather_than_a_division() -> None:
    arm = ArmInputs(group="g", name="a", condition="visible", assistant_steps=50)
    assert arm.contaminated_share == 0.0


def test_a_contaminated_dark_arm_raises_the_e21_caveat() -> None:
    """The case the author asked to be flagged, and the reason it matters.

    E2.1 is Recall(H) minus Recall(H-stripped), and H-stripped is the
    action/content view. Reasoning in the visible text survives the stripping,
    so the contrast is attenuated towards zero.
    """
    check = InputCheck(
        arms=[
            ArmInputs(
                group="qwen3",
                name="qwen3-nothink",
                condition="dark",
                rereadable_steps=100,
                contaminated_steps=20,
                derived={"n": 1},
                expected={"n": 1},
            )
        ],
        caveat_threshold=0.05,
    )
    caveats = check.contamination_caveats()
    assert len(caveats) == 1
    assert caveats[0]["condition"] == "dark"
    assert "lower bound" in caveats[0]["consequence"]
    assert "attenuated" in caveats[0]["consequence"]


def test_a_contaminated_visible_arm_gets_a_different_consequence() -> None:
    """The visible arm's H view contains the reasoning by design."""
    check = InputCheck(
        arms=[
            ArmInputs(
                group="qwen3",
                name="qwen3-on",
                condition="visible",
                rereadable_steps=100,
                contaminated_steps=20,
            )
        ],
        caveat_threshold=0.05,
    )
    consequence = check.contamination_caveats()[0]["consequence"]
    assert "by design" in consequence
    assert "lower bound" not in consequence


def test_a_share_at_the_threshold_does_not_raise_a_caveat() -> None:
    check = InputCheck(
        arms=[
            ArmInputs(
                group="g",
                name="a",
                condition="dark",
                rereadable_steps=100,
                contaminated_steps=5,
            )
        ],
        caveat_threshold=0.05,
    )
    assert check.contamination_caveats() == []


# --------------------------------------------------------------------------- #
# The committed record
# --------------------------------------------------------------------------- #


def test_the_record_says_whether_scoring_is_permitted() -> None:
    """§4: nothing in WP2 to WP5 may make a confirmatory call before the tag."""
    if not RECORD.is_file():
        pytest.skip("no WP2 record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    tag = record["prereg_tag"]
    assert tag["tag"] == "prereg-v2"
    assert tag["scoring_permitted"] == (tag["commit"] is not None)
    if not tag["scoring_permitted"]:
        assert "score" not in record["steps_run"]


def test_the_committed_input_check_passed_integrity() -> None:
    if not RECORD.is_file():
        pytest.skip("no WP2 record yet")
    check = json.loads(RECORD.read_text(encoding="utf-8"))["input_check"]
    assert check["integrity_ok"], check["integrity_failures"]
    for arm in check["arms"]:
        assert arm["counts_match"], arm["arm"]
        assert arm["v1_record_counts"], arm["arm"]
        assert arm["log_sha256"]


def test_the_action_definitions_really_do_diverge_on_these_inputs() -> None:
    """A-15 kept both definitions and promised this would be measured.

    If they agreed almost everywhere the choice would be cosmetic. They do not:
    the record should show divergence on most steps, which is why every number
    records which definition produced it.
    """
    if not RECORD.is_file():
        pytest.skip("no WP2 record yet")
    check = json.loads(RECORD.read_text(encoding="utf-8"))["input_check"]
    totals = check["totals"]
    assert totals["action_divergent_steps"] > 0
    share = totals["action_divergent_steps"] / totals["assistant_steps"]
    assert share > 0.5, (
        f"the two action definitions differ on only {share:.1%} of steps; "
        "A-15's sensitivity analysis may be unnecessary"
    )


def test_the_dark_arms_are_the_ones_with_rereadable_steps() -> None:
    """A sanity check on v1's own design, from v2's classifier.

    The visible arm should have no ABSENT or REDACTED step and the dark arm
    should have many. If this ever inverts, the arms are mislabelled and every
    WP2 number is about the wrong thing.
    """
    if not RECORD.is_file():
        pytest.skip("no WP2 record yet")
    check = json.loads(RECORD.read_text(encoding="utf-8"))["input_check"]
    by_condition = {
        arm["condition"]: arm["content_reasoning"]["rereadable_steps"]
        for arm in check["arms"]
    }
    assert by_condition["visible"] == 0
    assert by_condition["header on"] == 0
    assert by_condition["dark"] > 0
    assert by_condition["header off"] > 0
