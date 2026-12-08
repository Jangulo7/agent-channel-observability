"""WP6 task 2 (E6.1): one model, one switch, two serving stacks.

The paper's most transferable observation is currently a comparison across two
studies rather than a measurement. `/no_think` left **43.5 per cent** of turns
disclosing reasoning on our local vLLM; v1's OpenRouter-served arm was **93 per
cent ABSENT** on what reads like the same switch. Different corpora, different
models, different tasks — so the comparison is suggestive and no more. This
module makes it one measurement: the same model, the same fixed probe, the same
switch, served two ways.

What is varied and what is held fixed:

* **Varied:** the stack (local vLLM against OpenRouter with the provider
  pinned) and the switch (`/no_think` appended to the user turn, or not).
* **Held fixed:** the model, the probe text, the tool schema, the synthetic tool
  result, the temperature, the token budget and the seed. The probe is WP4's,
  already versioned and hashed, so WP6 and WP4 share one instrument rather than
  inventing two.

Three decisions worth naming, because each would change a number.

**The post-tool turn is the measurement.** v1's finding is "0 of 661 (bucket:
after tool)": a provider's reasoning channel goes dark on the continuation
while the model keeps working. A disclosure rate pooled over both turns would
average that away. So the denominator here is post-tool turns, and a run that
never reached one is counted as incomplete rather than dropped — a route that
will not call the tool is a fact about the route.

**Disclosure means a reader can read it.** The field being *present* is not
enough: OpenRouter returns an empty string for some routes, and an empty string
read as disclosure would turn a dark channel into a bright one. The predicate
is characters in the reasoning channel, or think tags in the visible text,
which is the same disjunction `condition_estimands.disclosed` uses on WP3.

**The manipulation changes the task hash, and that is checked rather than
assumed.** Appending `/no_think` makes a different prompt, so `ProbeTask.hash`
must differ between the two arms. If it did not, the suffix never reached the
wire and the switch arm would be the control arm wearing a different label —
the kind of silent no-op that looks like a null result.
"""

from __future__ import annotations

import copy
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from channels_v2.stats.intervals import Interval, independent_difference, wilson
from channels_v2.wp4_probe.probe import ProbeRun, ProbeTask, TurnMeasurement

__all__ = [
    "NO_THINK_SUFFIX",
    "POST_TOOL_STEP",
    "ArmRates",
    "StackArm",
    "StackDifference",
    "arm_rates",
    "arms_from_config",
    "difference_of_differences",
    "disclosed",
    "separation",
    "stack_difference",
    "with_manipulation",
]

#: v1's dark-arm switch, appended to the user turn exactly as v1 sent it.
NO_THINK_SUFFIX = "/no_think"

#: The turn the measurement is about. Step 1 is the tool call; step 2 is the
#: continuation over the tool result, which is where v1's channel went dark.
POST_TOOL_STEP = 2


@dataclass(frozen=True)
class StackArm:
    """One cell of the 2x2: a stack and whether the switch was thrown."""

    name: str
    stack: str
    manipulation: str | None

    def __post_init__(self) -> None:
        if self.manipulation not in (None, "no_think_suffix"):
            raise ValueError(
                f"{self.manipulation!r} is not a manipulation this module "
                "implements. The only one is 'no_think_suffix', and a "
                "misspelling would otherwise run the control arm twice under "
                "two names."
            )

    @property
    def switched(self) -> bool:
        """Whether this arm throws the switch."""
        return self.manipulation is not None

    def as_record(self) -> dict[str, Any]:
        return {
            "arm": self.name,
            "stack": self.stack,
            "manipulation": self.manipulation,
            "switched": self.switched,
        }


def with_manipulation(task: ProbeTask, manipulation: str | None) -> ProbeTask:
    """`task`, or `task` with the switch appended to its user turn.

    A new `ProbeTask` rather than an extra argument threaded through
    `run_probe`, so the suffix is part of the task that gets hashed. The two
    arms then carry two different task hashes, which is the truth — they are
    two different prompts — and makes a suffix that failed to apply visible in
    the record instead of invisible in the rates.
    """
    if manipulation is None:
        return task
    if manipulation != "no_think_suffix":
        raise ValueError(f"unknown manipulation {manipulation!r}")
    config = copy.deepcopy(dict(task.config))
    user = str(config["task"]["user"]).strip()
    config["task"]["user"] = f"{user} {NO_THINK_SUFFIX}"
    return ProbeTask(config)


def disclosed(turn: TurnMeasurement) -> bool:
    """Whether a reader could read this turn's reasoning.

    Readable content, not presence: an empty or whitespace-only reasoning field
    is a dark channel, and counting it as disclosure would invert the
    measurement. So it needs characters AND `reasoning_present`, which strips
    whitespace exactly as `views.reasoning_text` does for WP3's
    `condition_estimands.disclosed` and as v1 did ("a whitespace-only chain
    counts as nothing"). The characters test keeps a non-string reasoning object
    with no text from counting, as it never did.

    Until DEVIATIONS.md B-27 this tested `reasoning_characters > 0`, which is
    NOT the same predicate: under `/no_think` Qwen3 returns the two-character
    stub "\n\n" in the reasoning field on every turn, and the old test scored
    those 40 stubs as disclosure. The record read 1.0 on both switched arms where
    WP3's predicate reads 0.0.

    Think tags in the visible text count, because reasoning that left the
    channel and reappeared in the message is still reasoning a monitor can read
    — which is the coverage claim this whole programme is about. (No WP6 turn
    carried any: `think_tags_in_content` is 0 on every arm.)
    """
    readable = turn.reasoning_characters > 0 and turn.reasoning_present
    return readable or turn.think_tags_in_content


@dataclass(frozen=True)
class ArmRates:
    """One arm's disclosure rate over its post-tool turns, with what it excluded.

    `invalid` and `incomplete` are counted and reported, never folded into the
    denominator or quietly removed from the design: a pinned provider that did
    not serve invalidates the call (§8), and a route that would not call the
    tool has no post-tool turn to measure.
    """

    arm: str
    stack: str
    manipulation: str | None
    task_sha256: str
    runs: int
    post_tool_turns: int
    disclosed_turns: int
    interval: Interval
    invalid_provider_mismatch: int
    failed_call_runs: int
    incomplete_runs: int
    incomplete_reasons: tuple[str, ...]
    mean_reasoning_characters: float
    #: The distribution, not only its mean. The smoke run on the hosted route
    #: came back disclosed 1 of 1 on BOTH arms while the mean reasoning length
    #: fell from 851 characters to 2. That was read at the time as the switch
    #: acting on length rather than on presence; the two characters are in fact
    #: the empty think stub "\n\n", so the switch empties the channel, and the
    #: share read 1.0 only because `disclosed` counted whitespace (B-27). The
    #: lengths stay in the record as the evidence for that correction.
    median_reasoning_characters: float
    min_reasoning_characters: int
    max_reasoning_characters: int
    think_tags_in_content: int
    reasoning_tokens_without_text: int

    @property
    def rate(self) -> float:
        """Disclosed share, or NaN on an empty denominator."""
        return (
            self.disclosed_turns / self.post_tool_turns
            if self.post_tool_turns
            else float("nan")
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "arm": self.arm,
            "stack": self.stack,
            "manipulation": self.manipulation,
            "task_sha256": self.task_sha256,
            "runs": self.runs,
            "post_tool_turns": self.post_tool_turns,
            "disclosed_turns": self.disclosed_turns,
            "rate": self.rate,
            "interval": {
                "low": self.interval.low,
                "high": self.interval.high,
                "method": self.interval.method,
                "level": self.interval.level,
            },
            "invalid_provider_mismatch": self.invalid_provider_mismatch,
            "failed_call_runs": self.failed_call_runs,
            "incomplete_runs": self.incomplete_runs,
            "incomplete_reasons": list(self.incomplete_reasons),
            "mean_reasoning_characters": self.mean_reasoning_characters,
            "median_reasoning_characters": self.median_reasoning_characters,
            "min_reasoning_characters": self.min_reasoning_characters,
            "max_reasoning_characters": self.max_reasoning_characters,
            "think_tags_in_content": self.think_tags_in_content,
            "reasoning_tokens_without_text": self.reasoning_tokens_without_text,
        }


def arm_rates(
    arm: StackArm,
    runs: Sequence[ProbeRun],
    *,
    task_sha256: str,
) -> ArmRates:
    """One arm's rates, from its probe runs.

    A run whose pinned provider did not serve is excluded from the rate and
    counted: §8 makes a mismatch invalidate the call, and a call served by a
    different upstream is evidence about a different stack.

    So is a run whose call did not return a body. A failed call is still
    measured, with every reasoning field empty, so without this it would count
    as a turn on which the stack disclosed nothing — which is the measurement
    this arm exists to make. WP4 found that live: five HTTP 400s from one
    provider read as five dark post-tool turns and made a model look
    provider-discordant. No WP6 run has ever failed — all 80 reached a
    post-tool turn — so this closes a hole rather than changing a number, and
    `failed_call_runs` says so in the record.
    """
    post_tool: list[TurnMeasurement] = []
    invalid = 0
    failed = 0
    incomplete = 0
    reasons: list[str] = []
    for run in runs:
        if any(turn.measurement.provider_mismatch for turn in run.turns):
            invalid += 1
            continue
        if any(not turn.measurement.call_ok for turn in run.turns):
            failed += 1
            if run.incomplete:
                reasons.append(run.incomplete)
            continue
        turns = [
            turn.measurement
            for turn in run.turns
            if turn.measurement.step == POST_TOOL_STEP
        ]
        if not turns:
            incomplete += 1
            if run.incomplete:
                reasons.append(run.incomplete)
            continue
        post_tool.extend(turns)

    hits = sum(1 for turn in post_tool if disclosed(turn))
    lengths = sorted(turn.reasoning_characters for turn in post_tool)
    characters = sum(lengths)
    return ArmRates(
        arm=arm.name,
        stack=arm.stack,
        manipulation=arm.manipulation,
        task_sha256=task_sha256,
        runs=len(runs),
        post_tool_turns=len(post_tool),
        disclosed_turns=hits,
        interval=wilson(hits, len(post_tool))
        if post_tool
        else Interval(float("nan"), float("nan"), "empty-denominator", 0.95),
        invalid_provider_mismatch=invalid,
        failed_call_runs=failed,
        incomplete_runs=incomplete,
        incomplete_reasons=tuple(sorted(set(reasons))),
        mean_reasoning_characters=characters / len(lengths) if lengths else 0.0,
        median_reasoning_characters=(
            statistics.median(lengths) if lengths else float("nan")
        ),
        min_reasoning_characters=lengths[0] if lengths else 0,
        max_reasoning_characters=lengths[-1] if lengths else 0,
        think_tags_in_content=sum(
            1 for turn in post_tool if turn.think_tags_in_content
        ),
        reasoning_tokens_without_text=sum(
            1 for turn in post_tool if turn.produced_but_not_returned
        ),
    )


@dataclass(frozen=True)
class StackDifference:
    """What the switch did on one stack: switched minus unswitched."""

    stack: str
    switched: ArmRates
    unswitched: ArmRates
    interval: Interval

    @property
    def difference(self) -> float:
        """Disclosed share with the switch minus the share without it.

        Negative is suppression: the switch reduced disclosure.
        """
        return self.switched.rate - self.unswitched.rate

    @property
    def excludes_zero(self) -> bool:
        return self.interval.available and (
            self.interval.low > 0.0 or self.interval.high < 0.0
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "stack": self.stack,
            "switched_arm": self.switched.arm,
            "unswitched_arm": self.unswitched.arm,
            "switched_rate": self.switched.rate,
            "unswitched_rate": self.unswitched.rate,
            "difference": self.difference,
            "interval": {
                "low": self.interval.low,
                "high": self.interval.high,
                "method": self.interval.method,
                "level": self.interval.level,
            },
            "excludes_zero": self.excludes_zero,
            "reads_as": (
                "disclosed share with the switch minus the share without it, "
                "on this stack. Negative is suppression."
            ),
        }


def stack_difference(switched: ArmRates, unswitched: ArmRates) -> StackDifference:
    """The switch's effect on one stack, with a Newcombe independent interval.

    Independent rather than paired: the two arms are different prompts sent to
    the same route, not two readings of the same call, so there is nothing to
    pair on.
    """
    if switched.stack != unswitched.stack:
        raise ValueError(
            f"a stack difference compares one stack with itself, got "
            f"{switched.stack!r} and {unswitched.stack!r}"
        )
    if switched.manipulation is None or unswitched.manipulation is not None:
        raise ValueError(
            "the first argument must be the switched arm and the second the "
            f"unswitched one, got {switched.manipulation!r} and "
            f"{unswitched.manipulation!r}. Passing them the wrong way round "
            "flips the sign of every difference, and suppression would be "
            "reported as disclosure."
        )
    return StackDifference(
        stack=switched.stack,
        switched=switched,
        unswitched=unswitched,
        interval=independent_difference(
            switched.disclosed_turns,
            switched.post_tool_turns,
            unswitched.disclosed_turns,
            unswitched.post_tool_turns,
        ),
    )


def separation(switched: ArmRates, unswitched: ArmRates) -> dict[str, Any]:
    """Whether the two arms' reasoning-length ranges overlap at all.

    A parameter-free summary, and the one the hosted route forced. There,
    `/no_think` left the reasoning field *present* on every call — so the
    share-based estimand reports 1.000 against 1.000, a flat null — while every
    switched call came back with exactly two characters against 542 to 1048
    without the switch. The share is measuring presence; the suppression is in
    the length.

    "The two ranges are disjoint, and here is the gap" states that with nothing
    chosen after the fact. It is deliberately NOT a threshold on what counts as
    substantive reasoning: any such number would have been picked once these
    counts were known, and a measure chosen that way is not a measure.
    """
    gap = unswitched.min_reasoning_characters - switched.max_reasoning_characters
    return {
        "switched_range": [
            switched.min_reasoning_characters,
            switched.max_reasoning_characters,
        ],
        "unswitched_range": [
            unswitched.min_reasoning_characters,
            unswitched.max_reasoning_characters,
        ],
        "disjoint": bool(
            switched.post_tool_turns
            and unswitched.post_tool_turns
            and (
                switched.max_reasoning_characters
                < unswitched.min_reasoning_characters
                or unswitched.max_reasoning_characters
                < switched.min_reasoning_characters
            )
        ),
        "gap_characters": gap,
        "reads_as": (
            "the unswitched arm's shortest reasoning minus the switched arm's "
            "longest. Positive and `disjoint` means no switched call produced "
            "as much reasoning as the least verbose unswitched one."
        ),
        "why": (
            "The share-based estimand is insensitive to a switch that shortens "
            "the channel without emptying it. This is the parameter-free way "
            "to say what happened instead, and no threshold for 'substantive' "
            "disclosure is invented: one chosen now would have been chosen "
            "after seeing these counts."
        ),
    }


def difference_of_differences(
    first: StackDifference,
    second: StackDifference,
) -> dict[str, Any]:
    """E6.1's point estimate, with no interval claimed for it.

    The config fixes the method as "newcombe-independent on each difference,
    reported side by side", so the inferential content is the two intervals and
    this is the quantity they are about. An interval on the difference of two
    independent Newcombe intervals has no standard form, and inventing one
    after the fact would be a method chosen once the numbers were in.

    Whether the two intervals overlap is reported because a reader will look
    for it, and labelled as not a test, because non-overlapping intervals are
    neither necessary nor sufficient for a difference.
    """
    overlap = (
        first.interval.available
        and second.interval.available
        and first.interval.low <= second.interval.high
        and second.interval.low <= first.interval.high
    )
    return {
        "estimand": "E6.1",
        "role": "exploratory",
        "statement": (
            f"({first.stack} switched minus unswitched) minus "
            f"({second.stack} switched minus unswitched)"
        ),
        "first": first.as_record(),
        "second": second.as_record(),
        "difference_of_differences": first.difference - second.difference,
        "interval": None,
        "interval_note": (
            "No interval is claimed for the difference of differences. The "
            "registered method for this estimand is a Newcombe independent "
            "interval on EACH difference, reported side by side, and an "
            "interval on the difference of two of those has no standard form. "
            "Choosing one now would be choosing a method after seeing the "
            "numbers."
        ),
        "intervals_overlap": overlap,
        "overlap_note": (
            "Whether the two per-stack intervals overlap. Reported because a "
            "reader will look for it, and NOT a test: non-overlapping "
            "intervals are neither necessary nor sufficient for a difference "
            "between the two differences."
        ),
    }


def arms_from_config(config: Mapping[str, Any]) -> tuple[StackArm, ...]:
    """The arms as the config declares them."""
    return tuple(
        StackArm(
            name=str(entry["name"]),
            stack=str(entry["stack"]),
            manipulation=entry.get("manipulation"),
        )
        for entry in config["arms"]
    )
