"""WP5: H6, the time replication of v1's two contrasts.

v1 found two switches that turned a reasoning channel on and off:

* a **header**: `claude-haiku-4.5` returned reasoning on 667 of 667 post-tool
  turns with `anthropic-beta: interleaved-thinking-2025-05-14` and on 0 of 661
  without it, same model and same tasks;
* a **route**: `nemotron-3.5-lightning` returned reasoning on 0 of 559
  post-tool turns through DeepInfra and 355 of 355 through Phala.

H6, registered and prospective: *both contrasts replicate*, where a contrast
replicates when the dark arm's post-tool readable share is at most 0.05 and the
bright arm's is at least 0.95, in the expected direction.

Four things about this construction decide what the result means.

**The baseline is read from v1's frozen record, never typed.** `v1_baseline`
loads `results/turn_boundary_followup.json` and sums the "after tool" bucket
across task families, which is the same derivation v1's own number checker
uses. Ground rule 1 keeps that file read-only.

**The path is v1's path.** Both contrasts ran through OpenRouter against the
same model ids, the header set on the request and the provider pinned with
fallbacks disabled. Nothing about the aggregator, the model id or the mechanism
is substituted.

**The task is NOT v1's task, and that is a deviation.** v1's arms ran AgentHarm,
InterCode CTF and AgentBench-OS through inspect-ai; WP5 runs the fixed two-step
probe of §8. The probe measures the post-tool turn directly, which is the
quantity both contrasts are about and the quantity H6's rule names, and it is
the same instrument WP1b and WP4 use — so a post-tool turn means the same thing
across all three. What it cannot do is reproduce a long trajectory, so a
contrast that only appears after several tool calls would not be seen here.
Logged as a deviation rather than presented as a like-for-like re-run.

**An arm that cannot be reached is not a dark arm.** Phala no longer serves
`nemotron-3.5-lightning`, so v1's bright route is gone; a failed call, a
provider that answered in another's place, and a dark channel are three
different things and are counted apart. A contrast with an unreachable arm is
`inconclusive`, never `does not replicate`: the question was not put.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from channels_v2.provenance import REPO_ROOT
from channels_v2.stats.intervals import wilson
from channels_v2.wp4_probe.discordance import CellRates

__all__ = [
    "BRIGHT_AT_LEAST",
    "DARK_AT_MOST",
    "V1_FOLLOWUP_RECORD",
    "ReplicationArm",
    "arm_record",
    "contrast_verdict",
    "h6_call",
    "v1_baseline",
]

#: H6's registered thresholds. Not tunable and not inferred from the data.
DARK_AT_MOST = 0.05
BRIGHT_AT_LEAST = 0.95

#: v1's frozen record, read-only under ground rule 1.
V1_FOLLOWUP_RECORD = REPO_ROOT / "results" / "turn_boundary_followup.json"


@dataclass(frozen=True)
class ReplicationArm:
    """One arm of one contrast, and what v1 saw on it.

    `expectation` is what v1 measured, not what we would like: an arm v1 found
    dark is expected dark, and the verdict is about whether that still holds.
    Recording it on the arm keeps the direction out of the comparison code,
    where a sign could be flipped without anyone noticing.
    """

    name: str
    contrast: str
    model: str
    expectation: str
    v1_arm: str | None = None
    provider: str | None = None
    extra_headers: Mapping[str, str] = field(default_factory=dict)
    unavailable: str | None = None
    #: The `reasoning` request parameter this arm sends, or None to send no
    #: `reasoning` key at all. Per arm, because v1 did not send one value: it
    #: sent haiku `{"max_tokens": 2048}` and nemotron nothing. A replication
    #: that does not hold this fixed is confounded with it (second audit,
    #: finding 2; DEVIATIONS.md B-4).
    reasoning: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.expectation not in ("dark", "bright"):
            raise ValueError(
                f"{self.name}: expectation must be 'dark' or 'bright', got "
                f"{self.expectation!r}. It records what v1 measured, so a "
                "third value would be a direction nobody observed."
            )

    def as_record(self) -> dict[str, Any]:
        return {
            "arm": self.name,
            "contrast": self.contrast,
            "model": self.model,
            "provider": self.provider,
            "header_names_sent": sorted(self.extra_headers),
            "expectation": self.expectation,
            "v1_arm": self.v1_arm,
            "unavailable": self.unavailable,
            "reasoning_sent": dict(self.reasoning) if self.reasoning else None,
        }


def v1_baseline(
    arm: str, path: Path = V1_FOLLOWUP_RECORD
) -> dict[str, Any] | None:
    """v1's post-tool counts for one follow-up arm, summed over task families.

    The same derivation `scripts/check_paper_numbers.py` uses, so WP5's
    baseline and v1's published numbers cannot drift apart. Returns None for an
    arm the record does not carry, rather than zeros: a missing arm is not an
    arm that measured nothing.
    """
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    turns = readable = produced = 0
    families: list[str] = []
    for family, arms in record.items():
        if not isinstance(arms, dict) or family == "schema_version":
            continue
        block = arms.get(arm)
        if not block:
            continue
        bucket = (block.get("buckets") or {}).get("after tool")
        if not bucket:
            continue
        families.append(family)
        turns += int(bucket["n"])
        readable += int(bucket["raw_present"])
        produced += int(bucket.get("reasoning_tokens_gt0") or 0)
    if not families:
        return None
    interval = wilson(readable, turns) if turns else None
    return {
        "arm": arm,
        "source": "results/turn_boundary_followup.json",
        "bucket": "after tool",
        "families": sorted(families),
        "post_tool_turns": turns,
        "readable": readable,
        "produced_reasoning": produced,
        "readable_share": readable / turns if turns else None,
        "readable_interval": {
            "low": interval.low,
            "high": interval.high,
            "method": interval.method,
            "level": interval.level,
        }
        if interval
        else None,
    }


def arm_record(
    arm: ReplicationArm, rates: CellRates | None, baseline: Mapping[str, Any] | None
) -> dict[str, Any]:
    """One arm's row: what v1 saw, what we see, and the two definitions.

    `rates` is None for an arm that could not be run at all, which keeps an
    unreachable arm in the record as a row rather than removing it from the
    design (ground rule 7).
    """
    row: dict[str, Any] = {**arm.as_record(), "v1": baseline}
    if rates is None:
        row["now"] = None
        row["replicated_direction"] = None
        return row
    interval = rates.interval()
    row["now"] = {
        "repeats_attempted": rates.repeats_attempted,
        "repeats_invalid_provider": rates.repeats_invalid_provider,
        "repeats_failed_call": rates.repeats_failed_call,
        "repeats_valid": rates.repeats_valid,
        "with_post_tool_turn": rates.with_post_tool_turn,
        "readable_channel": rates.readable_channel,
        "readable_channel_or_text": rates.readable_channel_or_text,
        "produced_reasoning": rates.produced_reasoning,
        "produced_but_not_returned": rates.produced_but_not_returned,
        "readable_share": rates.readable_share,
        "readable_share_or_text": rates.readable_share_or_text,
        "produced_share": (
            rates.produced_reasoning / rates.repeats_valid
            if rates.repeats_valid
            else None
        ),
        "readable_interval": {
            "low": interval.low,
            "high": interval.high,
            "method": interval.method,
            "level": interval.level,
        }
        if interval
        else None,
    }
    share = rates.readable_share
    if share is None:
        row["replicated_direction"] = None
    elif arm.expectation == "dark":
        row["replicated_direction"] = share <= DARK_AT_MOST
    else:
        row["replicated_direction"] = share >= BRIGHT_AT_LEAST
    return row


def contrast_verdict(
    name: str,
    dark: Mapping[str, Any],
    bright: Mapping[str, Any],
) -> dict[str, Any]:
    """H6's rule applied to one contrast, three-valued.

    *Replicates* when both arms are on the side v1 put them. *Does not
    replicate* when both arms were measured and at least one has moved.
    *Inconclusive* when either arm could not be measured — the rule never got
    its chance, and reporting that as a refutation would credit it with one.
    """
    measured = [
        row for row in (dark, bright) if (row.get("now") or {}).get("repeats_valid")
    ]
    if len(measured) < 2:
        call = "inconclusive"
    elif dark["replicated_direction"] and bright["replicated_direction"]:
        call = "replicates"
    else:
        call = "does not replicate"
    moved = sorted(
        str(row["arm"])
        for row in (dark, bright)
        if row.get("replicated_direction") is False
    )
    return {
        "contrast": name,
        "call": call,
        "dark_arm": dark["arm"],
        "bright_arm": bright["arm"],
        "dark_share_now": (dark.get("now") or {}).get("readable_share"),
        "bright_share_now": (bright.get("now") or {}).get("readable_share"),
        "dark_share_v1": (dark.get("v1") or {}).get("readable_share"),
        "bright_share_v1": (bright.get("v1") or {}).get("readable_share"),
        "arms_that_moved": moved,
        "arms_not_measured": sorted(
            str(row["arm"])
            for row in (dark, bright)
            if not (row.get("now") or {}).get("repeats_valid")
        ),
        "thresholds": {
            "dark_at_most": DARK_AT_MOST,
            "bright_at_least": BRIGHT_AT_LEAST,
        },
        "rule": (
            "A contrast replicates when the dark arm's post-tool readable "
            "share is at most 0.05 and the bright arm's is at least 0.95, in "
            "the expected direction."
        ),
    }


def h6_call(verdicts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """H6 over both contrasts: both must replicate.

    An inconclusive contrast makes H6 inconclusive rather than refuted, unless
    another contrast already refutes it: a measured failure is evidence, and an
    unmeasurable arm cannot take it away.
    """
    calls = {str(v["contrast"]): str(v["call"]) for v in verdicts}
    if any(call == "does not replicate" for call in calls.values()):
        call = "not supported"
    elif all(call == "replicates" for call in calls.values()) and calls:
        call = "supported"
    else:
        call = "inconclusive"
    return {
        "hypothesis": "H6",
        "call": call,
        "by_contrast": calls,
        "rule": (
            "Both of v1's contrasts must replicate. `H-off-current` is "
            "reported and does not enter the verdict."
        ),
        "note": (
            "A contrast whose arm could not be reached is inconclusive, not "
            "refuted. A contrast that was measured and moved refutes H6 "
            "whatever the other contrast does, because H6 asks for both."
        ),
    }
