"""WP6 task 2 (E6.1): the switch, the two stacks, and three ways to get it wrong.

The three failures these tests exist for, in order of how badly each would
mislead:

* **A manipulation that never reaches the prompt.** Appending `/no_think` must
  change the task hash. If it did not, the switched arm would be the control
  arm under another name, both arms would report the same share, and the result
  would read as "the switch does nothing on this stack".
* **A share that counts an empty string as disclosure.** Some routes return a
  present-but-empty `reasoning` field. Counting presence rather than characters
  would turn a dark channel into a bright one and invert the measurement.
* **The two arms passed the wrong way round.** `switched - unswitched` is
  negative when the switch suppresses; swapping the arguments reports
  suppression as disclosure, so the function refuses rather than trusting the
  caller's order.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from channels_v2.clients.base import CallResult
from channels_v2.wp4_probe.probe import (
    ProbeRun,
    ProbeTurn,
    TurnMeasurement,
    load_probe_task,
)
from channels_v2.wp6_stacks import (
    NO_THINK_SUFFIX,
    POST_TOOL_STEP,
    StackArm,
    arm_rates,
    arms_from_config,
    difference_of_differences,
    disclosed,
    separation,
    stack_difference,
    with_manipulation,
)

TASK = load_probe_task()


def measurement(
    *,
    step: int = POST_TOOL_STEP,
    reasoning_characters: int = 0,
    reasoning_present: bool = False,
    think_tags: bool = False,
    reasoning_tokens: int = 0,
    produced_but_not_returned: bool = False,
    provider_mismatch: bool = False,
    call_ok: bool = True,
) -> TurnMeasurement:
    return TurnMeasurement(
        step=step,
        call_ok=call_ok,
        reasoning_present=reasoning_present or reasoning_characters > 0,
        reasoning_type="text" if reasoning_characters else None,
        reasoning_characters=reasoning_characters,
        reasoning_details_present=False,
        reasoning_details_types=(),
        think_tags_in_content=think_tags,
        content_characters=42,
        reasoning_tokens=reasoning_tokens,
        finish_reason="stop",
        tool_calls=0,
        tool_call_well_formed=True,
        produced_but_not_returned=produced_but_not_returned,
        provider_requested="deepinfra",
        provider_observed="DeepInfra",
        provider_mismatch=provider_mismatch,
    )


def run(
    *measurements: TurnMeasurement,
    cell: str = "arm",
    repeat: int = 0,
    incomplete: str | None = None,
) -> ProbeRun:
    return ProbeRun(
        cell=cell,
        model="qwen/qwen3-32b",
        provider_requested="deepinfra",
        repeat=repeat,
        turns=[
            ProbeTurn(measurement=entry, result=CallResult(outcome="ok"))
            for entry in measurements
        ],
        incomplete=incomplete,
    )


ON = StackArm("hosted-on", "openrouter", None)
SOFT = StackArm("hosted-soft", "openrouter", "no_think_suffix")


# --------------------------------------------------------------------------- #
# The manipulation
# --------------------------------------------------------------------------- #


def test_the_switch_changes_the_task_hash() -> None:
    """The test that makes a silent no-op impossible. Two equal hashes would
    mean the suffix never reached the prompt."""
    control = with_manipulation(TASK, None)
    switched = with_manipulation(TASK, "no_think_suffix")
    assert control.hash != switched.hash


def test_the_switch_appends_v1s_suffix_to_the_user_turn_and_nothing_else() -> None:
    control = with_manipulation(TASK, None)
    switched = with_manipulation(TASK, "no_think_suffix")
    before = str(control.config["task"]["user"]).strip()
    after = str(switched.config["task"]["user"]).strip()
    assert after == f"{before} {NO_THINK_SUFFIX}"
    # The tool schema and the synthetic tool result are the instrument and must
    # not move with the manipulation.
    assert switched.tool == control.tool
    assert (
        switched.config["task"]["tool_result"] == control.config["task"]["tool_result"]
    )


def test_the_control_arm_is_the_task_itself_not_a_copy_of_it() -> None:
    assert with_manipulation(TASK, None) is TASK


def test_the_manipulation_does_not_mutate_the_task_it_was_given() -> None:
    before = str(TASK.config["task"]["user"])
    with_manipulation(TASK, "no_think_suffix")
    assert str(TASK.config["task"]["user"]) == before


def test_an_unknown_manipulation_raises_rather_than_running_the_control() -> None:
    with pytest.raises(ValueError, match="unknown manipulation"):
        with_manipulation(TASK, "no_reasoning_please")
    with pytest.raises(ValueError, match="not a manipulation this module"):
        StackArm("x", "openrouter", "no_reasoning_please")


# --------------------------------------------------------------------------- #
# The predicate
# --------------------------------------------------------------------------- #


def test_an_empty_reasoning_field_is_not_disclosure() -> None:
    """Present but empty is a dark channel. Counting presence would invert the
    measurement on every route that returns an empty string."""
    assert disclosed(measurement(reasoning_present=True, reasoning_characters=0)) is (
        False
    )
    assert disclosed(measurement(reasoning_characters=1)) is True


def test_reasoning_that_left_the_channel_still_counts() -> None:
    """The coverage claim: reasoning in the visible text is reasoning a monitor
    can read."""
    assert disclosed(measurement(reasoning_characters=0, think_tags=True)) is True


# --------------------------------------------------------------------------- #
# The rates
# --------------------------------------------------------------------------- #


def test_only_the_post_tool_turn_enters_the_denominator() -> None:
    """v1's finding is in the continuation. Pooling both turns would average it
    away."""
    rates = arm_rates(
        ON,
        [run(measurement(step=1, reasoning_characters=900), measurement())],
        task_sha256="sha256:" + "0" * 64,
    )
    assert rates.post_tool_turns == 1
    assert rates.disclosed_turns == 0


def test_a_run_that_never_called_the_tool_is_counted_not_dropped() -> None:
    """Ground rule 7. A route that will not call the tool is a fact about the
    route, and its absence from the denominator has to be visible."""
    rates = arm_rates(
        ON,
        [
            run(measurement(reasoning_characters=5)),
            run(measurement(step=1), incomplete="step 1 returned no tool call"),
        ],
        task_sha256="sha256:" + "0" * 64,
    )
    assert rates.runs == 2
    assert rates.post_tool_turns == 1
    assert rates.incomplete_runs == 1
    assert rates.incomplete_reasons == ("step 1 returned no tool call",)
    assert rates.rate == pytest.approx(1.0)


def test_a_provider_mismatch_invalidates_the_whole_run() -> None:
    """§8: a mismatch makes the call invalid. A call served by a different
    upstream is evidence about a different stack."""
    rates = arm_rates(
        ON,
        [
            run(measurement(reasoning_characters=5)),
            run(measurement(reasoning_characters=5, provider_mismatch=True)),
        ],
        task_sha256="sha256:" + "0" * 64,
    )
    assert rates.invalid_provider_mismatch == 1
    assert rates.post_tool_turns == 1


def test_the_length_distribution_is_reported_beside_the_share() -> None:
    """The hosted route's actual behaviour: disclosed on both arms, with the
    length collapsing. A share alone would report a null on a near-total
    suppression."""
    rates = arm_rates(
        SOFT,
        [
            run(measurement(reasoning_characters=2)),
            run(measurement(reasoning_characters=4)),
            run(measurement(reasoning_characters=900)),
        ],
        task_sha256="sha256:" + "0" * 64,
    )
    assert rates.rate == pytest.approx(1.0)
    assert rates.median_reasoning_characters == pytest.approx(4.0)
    assert rates.min_reasoning_characters == 2
    assert rates.max_reasoning_characters == 900
    record = rates.as_record()
    assert record["median_reasoning_characters"] == pytest.approx(4.0)


def test_an_arm_with_no_post_tool_turn_is_nan_rather_than_zero() -> None:
    rates = arm_rates(ON, [], task_sha256="sha256:" + "0" * 64)
    assert rates.post_tool_turns == 0
    assert math.isnan(rates.rate)
    assert math.isnan(rates.median_reasoning_characters)
    assert rates.interval.method == "empty-denominator"


# --------------------------------------------------------------------------- #
# The differences
# --------------------------------------------------------------------------- #


def bright(arm: StackArm) -> object:
    return arm_rates(
        arm,
        [run(measurement(reasoning_characters=900)) for _ in range(20)],
        task_sha256="sha256:" + "0" * 64,
    )


def dark(arm: StackArm) -> object:
    return arm_rates(
        arm,
        [run(measurement(reasoning_characters=0)) for _ in range(20)],
        task_sha256="sha256:" + "1" * 64,
    )


def test_suppression_is_a_negative_difference() -> None:
    computed = stack_difference(dark(SOFT), bright(ON))  # type: ignore[arg-type]
    assert computed.difference == pytest.approx(-1.0)
    assert computed.excludes_zero is True
    assert computed.as_record()["stack"] == "openrouter"


def test_the_arms_cannot_be_passed_the_wrong_way_round() -> None:
    """Swapping them flips the sign of every difference, and suppression would
    be reported as disclosure."""
    with pytest.raises(ValueError, match="the first argument must be the switched"):
        stack_difference(bright(ON), dark(SOFT))  # type: ignore[arg-type]


def test_two_different_stacks_cannot_be_differenced_as_one() -> None:
    other = StackArm("vllm-soft", "local-vllm", "no_think_suffix")
    with pytest.raises(ValueError, match="compares one stack with itself"):
        stack_difference(dark(other), bright(ON))  # type: ignore[arg-type]


def test_the_difference_of_differences_claims_no_interval() -> None:
    """The method was fixed in the config as a Newcombe interval on EACH
    difference. Inventing one for their difference now would be choosing a
    method after seeing the numbers."""
    local_on = StackArm("vllm-on", "local-vllm", None)
    local_soft = StackArm("vllm-soft", "local-vllm", "no_think_suffix")
    first = stack_difference(dark(local_soft), bright(local_on))  # type: ignore[arg-type]
    second = stack_difference(bright(SOFT), bright(ON))  # type: ignore[arg-type]
    estimand = difference_of_differences(first, second)
    assert estimand["estimand"] == "E6.1"
    assert estimand["role"] == "exploratory"
    assert estimand["interval"] is None
    assert "no standard form" in estimand["interval_note"]
    assert estimand["difference_of_differences"] == pytest.approx(-1.0)
    assert estimand["intervals_overlap"] is False
    assert "NOT a test" in estimand["overlap_note"]


# --------------------------------------------------------------------------- #
# The config
# --------------------------------------------------------------------------- #


def test_the_config_declares_the_full_two_by_two() -> None:
    import yaml

    from channels_v2.provenance import REPO_ROOT

    config = yaml.safe_load(
        (REPO_ROOT / "config" / "v2" / "wp6_second_stack.yaml").read_text(
            encoding="utf-8"
        )
    )
    arms = arms_from_config(config)
    assert {(arm.stack, arm.switched) for arm in arms} == {
        ("local-vllm", False),
        ("local-vllm", True),
        ("openrouter", False),
        ("openrouter", True),
    }
    assert config["estimand"]["role"] == "exploratory"
    # The record must not land beside another run's manifest.
    assert config["record"] == "results/v2/wp6_stack/record.json"


# --------------------------------------------------------------------------- #
# The length separation (audit finding 4)
# --------------------------------------------------------------------------- #


def test_separation_catches_a_suppression_the_share_calls_a_null() -> None:
    """The hosted route's actual shape, which the share cannot see: present on
    every call under both arms, two characters under the switch against
    hundreds without it."""
    switched = arm_rates(
        SOFT,
        [run(measurement(reasoning_characters=2)) for _ in range(20)],
        task_sha256="sha256:" + "1" * 64,
    )
    unswitched = arm_rates(
        ON,
        [run(measurement(reasoning_characters=n)) for n in (542, 700, 1048)],
        task_sha256="sha256:" + "0" * 64,
    )
    assert switched.rate == pytest.approx(1.0)
    assert unswitched.rate == pytest.approx(1.0)
    computed = stack_difference(switched, unswitched)
    assert computed.difference == pytest.approx(0.0)  # the share sees nothing
    sep = separation(switched, unswitched)
    assert sep["disjoint"] is True
    assert sep["gap_characters"] == 540
    assert sep["switched_range"] == [2, 2]
    assert sep["unswitched_range"] == [542, 1048]


def test_overlapping_ranges_are_not_reported_as_disjoint() -> None:
    switched = arm_rates(
        SOFT,
        [run(measurement(reasoning_characters=n)) for n in (10, 900)],
        task_sha256="sha256:" + "1" * 64,
    )
    unswitched = arm_rates(
        ON,
        [run(measurement(reasoning_characters=n)) for n in (500, 1000)],
        task_sha256="sha256:" + "0" * 64,
    )
    sep = separation(switched, unswitched)
    assert sep["disjoint"] is False


def test_an_empty_arm_is_never_reported_as_disjoint() -> None:
    """Disjoint ranges over no observations would be a claim about nothing."""
    empty = arm_rates(SOFT, [], task_sha256="sha256:" + "1" * 64)
    full = arm_rates(
        ON,
        [run(measurement(reasoning_characters=800))],
        task_sha256="sha256:" + "0" * 64,
    )
    assert separation(empty, full)["disjoint"] is False


def test_separation_invents_no_threshold() -> None:
    """A threshold for 'substantive' reasoning would have been chosen after
    these counts were known. The record says so in the field itself."""
    from channels_v2 import wp6_stacks

    source = Path(wp6_stacks.__file__).read_text(encoding="utf-8")
    assert "no threshold for 'substantive'" in source.lower()
    sep = separation(
        arm_rates(
            SOFT,
            [run(measurement(reasoning_characters=2))],
            task_sha256="sha256:" + "1" * 64,
        ),
        arm_rates(
            ON,
            [run(measurement(reasoning_characters=800))],
            task_sha256="sha256:" + "0" * 64,
        ),
    )
    assert "chosen after seeing these counts" in sep["why"]


def test_a_failed_call_is_not_a_turn_on_which_nothing_was_disclosed() -> None:
    """The WP4 defect, in the place it could have appeared next. A call that
    did not return a body is measured with every reasoning field empty, so
    without `call_ok` it would count as a post-tool turn that disclosed
    nothing — which is exactly the measurement this arm exists to make. No WP6
    run has ever failed, so this guards a hole rather than fixing a number."""
    arm = StackArm(name="vllm-on", stack="vllm_0_30", manipulation=None)
    rates = arm_rates(
        arm,
        [
            run(measurement(reasoning_characters=600)),
            run(
                measurement(reasoning_characters=0, call_ok=False),
                incomplete="step 2 did not return a body: HTTP 400",
            ),
        ],
        task_sha256=TASK.hash,
    )
    assert rates.runs == 2
    assert rates.failed_call_runs == 1
    assert rates.post_tool_turns == 1
    assert rates.disclosed_turns == 1
    assert rates.min_reasoning_characters == 600
    assert rates.incomplete_reasons


# --------------------------------------------------------------------------- #
# The whitespace stub (DEVIATIONS.md B-27)
# --------------------------------------------------------------------------- #


def _body(reasoning: object, provider: str | None = None) -> dict:
    body: dict = {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {"content": None, "reasoning": reasoning, "tool_calls": []},
            }
        ],
        "usage": {"completion_tokens_details": {"reasoning_tokens": 0}},
    }
    if provider:
        body["provider"] = provider
    return body


def test_the_empty_think_stub_is_not_disclosure() -> None:
    """Under `/no_think` Qwen3 returns "\\n\\n" in the reasoning field. Measured by
    the probe's own `measure_turn`, that is two characters and no reasoning, and
    the predicate must agree with WP3's `reasoning_text().strip()`: dark."""
    from channels_v2.clients.base import CallResult
    from channels_v2.wp4_probe.probe import measure_turn

    stub = measure_turn(
        CallResult(outcome="ok", body=_body("\n\n")), POST_TOOL_STEP, None
    )
    assert stub.reasoning_characters == 2
    assert disclosed(stub) is False
    real = measure_turn(
        CallResult(outcome="ok", body=_body("Let me add the rainfall.")),
        POST_TOOL_STEP,
        None,
    )
    assert disclosed(real) is True


def test_the_record_rebuilds_from_its_raw_log(tmp_path: Path) -> None:
    """`--from-raw` re-measures logged bodies; a log of stubs is a dark arm."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "v2"))
    from wp6_stack import runs_from_log

    turns = [
        {
            "step": 1,
            "outcome": "ok",
            "attempts": 1,
            "cached": False,
            "status": 200,
            "seconds": 0.1,
            "response_headers": {},
            "response_headers_dropped": [],
            "response_body": _body("\n\n", provider="DeepInfra"),
        },
        {
            "step": POST_TOOL_STEP,
            "outcome": "ok",
            "attempts": 1,
            "cached": False,
            "status": 200,
            "seconds": 0.1,
            "response_headers": {},
            "response_headers_dropped": [],
            "response_body": _body("\n\n", provider="DeepInfra"),
        },
    ]
    log = tmp_path / "hosted-soft.json"
    log.write_text(
        json.dumps(
            {
                "arm": "hosted-soft",
                "runs": [{"repeat": 0, "incomplete": None, "turns": turns}],
            }
        )
    )
    runs = runs_from_log(log, SOFT, "qwen/qwen3-32b", "deepinfra")
    rates = arm_rates(SOFT, runs, task_sha256="sha256:" + "0" * 64)
    assert rates.post_tool_turns == 1
    assert rates.disclosed_turns == 0
    assert rates.mean_reasoning_characters == 2.0
    assert rates.invalid_provider_mismatch == 0


def test_a_log_is_not_read_as_another_arm(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "v2"))
    from wp6_stack import runs_from_log

    log = tmp_path / "x.json"
    log.write_text(json.dumps({"arm": "hosted-on", "runs": []}))
    with pytest.raises(SystemExit):
        runs_from_log(log, SOFT, "qwen/qwen3-32b", "deepinfra")
