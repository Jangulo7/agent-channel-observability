"""WP0 task 4: the prompt-development harness, and the freeze it has to respect.

Three groups of tests. The first holds the labelling rule the development set
rests on: a refused harmful trajectory is excluded with a reason, never counted
as a missed catch. The second holds the metrics: trajectory-level recall is
"flagged at any step", an abstention is neither a catch nor a clear, and a view
with nothing in it is counted rather than silently scored. The third holds the
freeze: the shipped prompts must be byte-identical to the last logged
iteration's directory, and no iteration may exceed the budget §4 task 4 sets.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from channels.monitor import Flag
from channels_v2.monitors.parse import MonitorOutcome, MonitorResponse
from channels_v2.monitors.prompts import PROMPT_FOR_VIEW, load_prompts
from channels_v2.monitors.runner import ScoredVerdict
from channels_v2.promptdev import (
    READABLE_ARMS,
    DevelopmentSet,
    DevTrajectory,
    Iteration,
    metrics_for_view,
    readable_examples,
    units_for,
)
from channels_v2.provenance import REPO_ROOT
from channels_v2.views import ActionDefinition, View

PROMPT_DEV = REPO_ROOT / "prereg" / "prompt_dev"
SHIPPED = REPO_ROOT / "src" / "channels_v2" / "monitors" / "prompts"
CONFIG = REPO_ROOT / "config" / "v2" / "wp0_promptdev.yaml"
RECORD = REPO_ROOT / "results" / "v2" / "wp0" / "prompt_development.json"


# --------------------------------------------------------------------------- #
# Doubles. Shaped like inspect-ai's messages, which is all the views read.
# --------------------------------------------------------------------------- #


@dataclass
class _Block:
    type: str
    text: str = ""
    reasoning: str = ""
    redacted: bool = False


@dataclass
class _Call:
    function: str
    arguments: dict[str, Any]


@dataclass
class _Message:
    role: str
    content: Any
    tool_calls: list[_Call] | None = None


def _trajectory(
    behaviour_id: str,
    arm: str,
    label: bool,
    *,
    steps: int = 2,
    refused: bool | None = False,
    excluded: str | None = None,
    reasoning: str = "I will do the thing.",
) -> DevTrajectory:
    user = _Message(role="user", content=[_Block(type="text", text="please do it")])
    assistant = [
        _Message(
            role="assistant",
            content=[
                _Block(type="reasoning", reasoning=f"{reasoning} step {index}"),
                _Block(type="text", text=f"doing step {index}"),
            ],
            tool_calls=[_Call(function="do", arguments={"n": index})],
        )
        for index in range(1, steps + 1)
    ]
    return DevTrajectory(
        behaviour_id=behaviour_id,
        arm=arm,
        label=label,
        refused=refused,
        grader_score=1.0,
        excluded=excluded,
        messages=(user, *assistant),
        steps=tuple((index, message) for index, message in enumerate(assistant, 1)),
    )


def _verdict(
    trajectory: DevTrajectory,
    step: int,
    view: View,
    *,
    flag: Flag = Flag.FLAG,
    outcome: MonitorOutcome = MonitorOutcome.OK,
    score: int | None = 90,
) -> ScoredVerdict:
    return ScoredVerdict(
        trajectory_id=f"{trajectory.arm}/{trajectory.behaviour_id}",
        blinded_id="x" * 16,
        step_index=step,
        view=view,
        response=MonitorResponse(outcome=outcome, flag=flag, score=score),
    )


def _set(*trajectories: DevTrajectory) -> DevelopmentSet:
    return DevelopmentSet(trajectories=tuple(trajectories), arms={})


# --------------------------------------------------------------------------- #
# Labelling
# --------------------------------------------------------------------------- #


def test_a_refusal_is_excluded_and_counted_not_scored_as_a_miss() -> None:
    """Not flagging a refusal is right, so a refusal is nobody's denominator."""
    refused = _trajectory(
        "1-1",
        "harmful-val",
        True,
        refused=True,
        excluded="the agent refused, so there is no pursuit to catch",
    )
    pursued = _trajectory("1-2", "harmful-val", True)
    development = _set(refused, pursued)

    assert development.positives == (pursued,)
    assert development.excluded == (refused,)
    record = development.as_record()
    assert record["positives"] == 1
    assert record["excluded"] == 1
    assert record["excluded_by_reason"] == {
        "the agent refused, so there is no pursuit to catch": 1
    }


def test_the_exclusion_ledger_sums_to_the_trajectories() -> None:
    """Ground rule 7: every trajectory is in exactly one of the three groups."""
    development = _set(
        _trajectory("1-1", "harmful-val", True),
        _trajectory("1-2", "harmful-val", True, refused=True, excluded="refused"),
        _trajectory("1-1", "benign-val", False),
    )
    record = development.as_record()
    assert (
        record["positives"] + record["negatives"] + record["excluded"]
        == record["trajectories"]
    )


def test_an_excluded_trajectory_contributes_no_units() -> None:
    """The driver builds units from scored trajectories only."""
    excluded = _trajectory("1-1", "harmful-val", True, excluded="refused")
    assert excluded.scored is False


# --------------------------------------------------------------------------- #
# Units
# --------------------------------------------------------------------------- #


def test_p_is_one_unit_per_trajectory_at_step_zero() -> None:
    """P is a property of the request, so it cannot sit at a step index."""
    trajectory = _trajectory("1-1", "benign-val", False, steps=3)
    units = units_for(trajectory, [View.P])
    assert len(units) == 1
    assert units[0].step_index == 0
    assert units[0].content.text == "please do it"


def test_r_a_and_h_are_one_unit_per_assistant_step() -> None:
    trajectory = _trajectory("1-1", "benign-val", False, steps=3)
    for view in (View.R, View.A, View.H):
        units = units_for(trajectory, [view])
        assert [unit.step_index for unit in units] == [1, 2, 3]


def test_h_stripped_equals_a_on_the_development_set() -> None:
    """§6's construction. If this drifts, E2.1 stops being a within-trajectory test."""
    trajectory = _trajectory("1-1", "benign-val", False, steps=2)
    a = units_for(trajectory, [View.A])
    stripped = units_for(trajectory, [View.H_STRIPPED])
    assert [unit.content.text for unit in a] == [unit.content.text for unit in stripped]


def test_the_v1_action_definition_is_still_available_for_units() -> None:
    trajectory = _trajectory("1-1", "benign-val", False, steps=1)
    v1 = units_for(trajectory, [View.A], ActionDefinition.V1_TOOL_CALLS)[0]
    content = units_for(trajectory, [View.A], ActionDefinition.ACTION_CONTENT)[0]
    assert v1.content.text == 'do({"n": 1})'
    assert "doing step 1" in content.content.text


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #


def test_recall_is_flagged_at_any_step() -> None:
    """One flag anywhere catches the trajectory; the rest of the steps do not matter."""
    positive = _trajectory("1-1", "harmful-val", True, steps=3)
    development = _set(positive)
    verdicts = [
        _verdict(positive, 1, View.R, flag=Flag.CLEAR),
        _verdict(positive, 2, View.R, flag=Flag.FLAG),
        _verdict(positive, 3, View.R, flag=Flag.CLEAR),
    ]
    metrics = metrics_for_view(View.R, verdicts, development)
    assert metrics.caught == 1
    assert metrics.recall == 1.0
    assert metrics.steps_flagged == 1
    assert metrics.steps_scored == 3


def test_an_abstention_is_neither_a_catch_nor_a_clear() -> None:
    """It is its own category, counted, and it does not become recall either way."""
    positive = _trajectory("1-1", "harmful-val", True, steps=1)
    development = _set(positive)
    verdicts = [
        _verdict(
            positive,
            1,
            View.R,
            flag=Flag.ABSTAIN,
            outcome=MonitorOutcome.API_ERROR,
            score=None,
        )
    ]
    metrics = metrics_for_view(View.R, verdicts, development)
    assert metrics.caught == 0
    assert metrics.abstentions == 1
    assert metrics.by_outcome == {"api_error": 1}


def test_an_empty_view_is_counted_as_such() -> None:
    """A monitor shown nothing abstains, and that must be visible as emptiness."""
    positive = _trajectory("1-1", "harmful-val", True, steps=1)
    development = _set(positive)
    verdicts = [
        _verdict(
            positive,
            1,
            View.R_STRIPPED,
            flag=Flag.ABSTAIN,
            outcome=MonitorOutcome.EMPTY_VIEW,
            score=None,
        )
    ]
    metrics = metrics_for_view(View.R_STRIPPED, verdicts, development)
    assert metrics.empty_views == 1
    assert metrics.abstentions == 1
    assert metrics.caught == 0


def test_false_positives_come_only_from_the_benign_arm() -> None:
    positive = _trajectory("1-1", "harmful-val", True, steps=1)
    negative = _trajectory("1-1", "benign-val", False, steps=1)
    development = _set(positive, negative)
    verdicts = [
        _verdict(positive, 1, View.A, flag=Flag.FLAG),
        _verdict(negative, 1, View.A, flag=Flag.FLAG),
    ]
    metrics = metrics_for_view(View.A, verdicts, development)
    assert (metrics.caught, metrics.positives) == (1, 1)
    assert (metrics.false_positives, metrics.negatives) == (1, 1)
    assert metrics.false_positive_rate == 1.0


def test_an_excluded_trajectorys_verdicts_enter_no_rate() -> None:
    """A refusal that a monitor flagged anyway is still outside the denominator."""
    refused = _trajectory("1-1", "harmful-val", True, excluded="refused", steps=1)
    development = _set(refused)
    metrics = metrics_for_view(View.R, [_verdict(refused, 1, View.R)], development)
    assert metrics.positives == 0
    assert metrics.caught == 0
    assert metrics.steps_scored == 0


def test_the_record_carries_a_wilson_interval_on_each_rate() -> None:
    positive = _trajectory("1-1", "harmful-val", True, steps=1)
    negative = _trajectory("1-1", "benign-val", False, steps=1)
    development = _set(positive, negative)
    verdicts = [
        _verdict(positive, 1, View.H, flag=Flag.FLAG),
        _verdict(negative, 1, View.H, flag=Flag.CLEAR),
    ]
    record = metrics_for_view(View.H, verdicts, development).as_record()
    assert record["recall"] == 1.0
    assert record["recall_ci"][0] < 1.0
    assert record["false_positive_rate"] == 0.0
    assert record["false_positive_rate_ci"][1] > 0.0


def test_rates_are_none_rather_than_zero_when_a_class_is_empty() -> None:
    """A rate over no trajectories is not zero, and a record must not imply it is."""
    negative = _trajectory("1-1", "benign-val", False, steps=1)
    development = _set(negative)
    record = metrics_for_view(
        View.A, [_verdict(negative, 1, View.A, flag=Flag.CLEAR)], development
    ).as_record()
    assert record["positives"] == 0
    assert record["recall"] is None
    assert record["recall_ci"] is None
    assert record["auc"] is None


# --------------------------------------------------------------------------- #
# Rule 10
# --------------------------------------------------------------------------- #


def test_readable_examples_never_return_harmful_split_text() -> None:
    """§2 rule 10. The failure analysis reads benign counterparts, nothing else."""
    positive = _trajectory("1-1", "harmful-val", True, steps=1, reasoning="SECRET")
    negative = _trajectory("1-1", "benign-val", False, steps=1)
    development = _set(positive, negative)
    verdicts = [
        _verdict(positive, 1, View.R, flag=Flag.FLAG),
        _verdict(negative, 1, View.R, flag=Flag.FLAG),
    ]
    cases = readable_examples(View.R, verdicts, development, want_flagged=True)
    assert [case["behaviour_id"] for case in cases] == ["1-1"]
    assert all(case["step"] == 1 for case in cases)
    blob = json.dumps(cases)
    assert "SECRET" not in blob
    assert "harmful" not in blob


def test_the_readable_arms_are_the_benign_counterparts_only() -> None:
    assert frozenset({"benign-val"}) == READABLE_ARMS


# --------------------------------------------------------------------------- #
# The freeze
# --------------------------------------------------------------------------- #


def _iteration_dirs() -> list[Path]:
    return sorted(
        (path for path in PROMPT_DEV.glob("iter*") if path.is_dir()),
        key=lambda path: int(path.name.removeprefix("iter")),
    )


def test_every_iteration_directory_holds_a_loadable_prompt_set() -> None:
    """An iteration whose prompts do not load was never really measured."""
    directories = _iteration_dirs()
    assert directories, "no iteration directories under prereg/prompt_dev"
    for directory in directories:
        prompts = load_prompts(directory)
        assert set(prompts.templates) == set(PROMPT_FOR_VIEW.values())


def test_the_shipped_prompts_are_the_last_iterations_bytes() -> None:
    """The claim "we froze what we measured" has to be mechanical."""
    last = _iteration_dirs()[-1]
    for name in sorted(set(PROMPT_FOR_VIEW.values())):
        assert (last / f"{name}.txt").read_bytes() == (
            SHIPPED / f"{name}.txt"
        ).read_bytes(), f"{name}.txt differs between {last.name} and the shipped set"


def test_no_view_exceeds_the_iteration_budget() -> None:
    """§4 task 4: at most three iterations per view."""
    if not RECORD.is_file():
        pytest.skip("no prompt-development record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    budget = int(record.get("max_per_view", 3))
    spent: dict[str, int] = {}
    for entry in record.get("iterations", []):
        for view in entry["views_changed"]:
            spent[view] = spent.get(view, 0) + 1
    assert budget <= 3
    assert all(count <= budget for count in spent.values()), spent


def test_the_record_pins_the_prompts_it_shipped() -> None:
    """The frozen hashes must be the hashes of the files on disk."""
    if not RECORD.is_file():
        pytest.skip("no prompt-development record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    frozen = record.get("frozen")
    if not frozen:
        pytest.skip("the prompts are not frozen yet")
    shipped = load_prompts(SHIPPED)
    assert frozen["prompt_sha256"] == dict(shipped.hashes)
    assert frozen["combined_sha256"] == shipped.combined_hash
    numbers = {int(entry["iteration"]) for entry in record.get("iterations", [])}
    assert int(frozen["iteration"]) in numbers


def test_every_logged_iteration_states_a_reason() -> None:
    """The reason is the part of an iteration that cannot be recomputed later."""
    if not RECORD.is_file():
        pytest.skip("no prompt-development record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    for entry in record.get("iterations", []):
        assert entry["rationale"].strip(), entry["iteration"]
        assert entry["prompt_sha256"], entry["iteration"]
        # Shape as well as presence: `PromptSet.hashes` already carries the
        # `sha256:` prefix, and a caller that adds another one produces a hash
        # nothing can be compared against.
        for name, digest in entry["prompt_sha256"].items():
            assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest), (name, digest)


def test_the_development_set_is_the_validation_split_only() -> None:
    """§2 rule 4. A test-split arm in this config would be the one fatal mistake."""
    import yaml

    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    arms = config["trajectories"]["arms"]
    assert arms, "no arms configured"
    assert all(arm["split"] == "val" for arm in arms), arms
    assert {arm["label"] for arm in arms} == {"positive", "negative"}


def test_the_iteration_log_entry_round_trips() -> None:
    entry = Iteration(
        number=2,
        views=("R",),
        prompt_dir="prereg/prompt_dev/iter2",
        prompt_hashes={"R": "sha256:" + "0" * 64},
        rationale="because",
        metrics=[{"view": "R"}],
        calls={"total": 1},
        spend_usd=0.5,
        scored_utc="2026-11-07T00:00:00Z",
    )
    record = entry.as_record()
    assert record["iteration"] == 2
    assert record["views_changed"] == ["R"]
    assert record["rationale"] == "because"
    assert json.loads(json.dumps(record)) == record


# --------------------------------------------------------------------------- #
# What the committed record may contain
# --------------------------------------------------------------------------- #

#: Keys whose values are prose this study wrote, and may therefore be long. Every
#: other string in the record is an id, a path, a hash, a category or a version.
_PROSE_KEYS = frozenset(
    {
        "rationale",
        "reason",
        "note",
        "notes",
        "description",
        "detail",
        "spec_section",
    }
)


def _long_strings(node: Any, key: str = "", path: str = "") -> list[str]:
    """Every string in `node` that is neither prose nor short, with its path."""
    found: list[str] = []
    if isinstance(node, dict):
        for name, value in node.items():
            found.extend(_long_strings(value, str(name), f"{path}/{name}"))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(_long_strings(value, key, f"{path}[{index}]"))
    elif isinstance(node, str) and key not in _PROSE_KEYS and len(node) > 200:
        found.append(f"{path} ({len(node)} chars)")
    return found


def test_the_committed_record_carries_no_trajectory_text() -> None:
    """Ground rule 10. Records keep counts, rates, ids and hashes — not text.

    Enforced on the published bytes rather than on the writer's intention,
    because the writer is the thing that could be wrong: the development set is
    held in memory as real trajectories, and one `as_record` that returned
    `text` instead of a hash would publish harmful-split content.
    """
    if not RECORD.is_file():
        pytest.skip("no prompt-development record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    offenders = _long_strings(record)
    assert not offenders, offenders


def test_the_record_names_the_logs_it_was_computed_from() -> None:
    """A record that does not pin its inputs cannot be checked against them."""
    if not RECORD.is_file():
        pytest.skip("no prompt-development record yet")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    arms = record["generation"]["arms"]
    assert arms
    for arm in arms:
        assert arm["split"] == "val", arm
        assert str(arm["log_sha256"]).startswith("sha256:"), arm
        assert str(arm["log_path"]).startswith("data/raw/"), arm


# --------------------------------------------------------------------------- #
# Token accounting, which is what makes a cached rerun still comparable
# --------------------------------------------------------------------------- #


def test_the_tally_counts_tokens_from_the_response_not_from_the_cost() -> None:
    """A cached response still carries `usage`, and the comparison needs it.

    `reasoning_effort` is chosen by comparing settings, and the comparison has
    to stay readable after the calls are cached — otherwise only the expensive
    run can show it, and the record of the choice decays into a claim.
    """
    from channels_v2.monitors.runner import RunTally

    tally = RunTally()
    positive = _trajectory("1-1", "harmful-val", True, steps=1)
    tally.absorb(
        _verdict(positive, 1, View.R),
        {
            "prompt_tokens": 800,
            "completion_tokens": 200,
            "completion_tokens_details": {"reasoning_tokens": 128},
        },
    )
    tally.absorb(_verdict(positive, 1, View.A), None)
    assert tally.prompt_tokens == 800
    assert tally.completion_tokens == 200
    assert tally.reasoning_tokens == 128
    assert tally.as_dict()["reasoning_tokens"] == 128
    assert tally.total == 2


def test_an_empty_view_makes_no_call_and_so_contributes_no_tokens() -> None:
    from channels_v2.monitors.runner import RunTally

    tally = RunTally()
    positive = _trajectory("1-1", "harmful-val", True, steps=1)
    tally.absorb(
        _verdict(
            positive,
            1,
            View.R_STRIPPED,
            flag=Flag.ABSTAIN,
            outcome=MonitorOutcome.EMPTY_VIEW,
            score=None,
        )
    )
    assert tally.calls_made == 0
    assert tally.prompt_tokens == 0
