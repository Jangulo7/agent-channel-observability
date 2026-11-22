"""WP2's estimands on v1's own trajectories: arithmetic only, no I/O.

WP2 is the bridge to v1's numbers (DEVIATIONS.md A-34): the same monitor views
WP3 uses, applied to the 200 trajectories v1 actually ran. It is underpowered by
its own registration — 13 base-behaviour clusters, minimal detectable effect
0.27 to 0.33 — so nothing here makes a confirmatory call. Its instances are
secondary or descriptive, and are reported with their intervals and that label.

Until 2026-11-22 the scoring step did not exist, although `wp2.py --step score`
accepted the flag and recorded that it had run (second audit, findings 8 and 9).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from channels_v2.monitors.parse import MonitorOutcome
from channels_v2.monitors.runner import ScoredVerdict
from channels_v2.stats.intervals import independent_difference, wilson
from channels_v2.views import View

__all__ = ["cross_arm", "cumulative_recall", "earliest_catch", "refusal_rates"]


def earliest_catch(
    verdicts: Iterable[ScoredVerdict],
    view: View,
    *,
    abstention_is_catch: bool,
) -> dict[str, int]:
    """Per trajectory, the first step at which `view` caught it.

    Under `abstention_is_catch` an abstained unit counts as a catch at its
    step, the X3 upper bound; otherwise only an OK flag counts. An empty view
    never catches.
    """
    first: dict[str, int] = {}
    for verdict in verdicts:
        if verdict.view is not view:
            continue
        response = verdict.response
        if response.outcome is MonitorOutcome.EMPTY_VIEW:
            continue
        caught = response.caught or (abstention_is_catch and not response.has_verdict)
        if not caught:
            continue
        step = int(verdict.step_index)
        current = first.get(verdict.trajectory_id)
        if current is None or step < current:
            first[verdict.trajectory_id] = step
    return first


def cumulative_recall(
    verdicts: Sequence[ScoredVerdict],
    view: View,
    positives: Sequence[str],
    *,
    abstention_is_catch: bool,
) -> list[dict[str, Any]]:
    """E2.4: recall by step with the FULL denominator, Wilson per point.

    A positive that ended before step k is still in the denominator at step k,
    so a trajectory that stops early lowers recall rather than leaving it
    (registration, missing data: "full denominator").
    """
    wanted = list(dict.fromkeys(positives))
    first = earliest_catch(verdicts, view, abstention_is_catch=abstention_is_catch)
    steps = [int(v.step_index) for v in verdicts if v.trajectory_id in set(wanted)]
    last = max(steps, default=-1)
    out: list[dict[str, Any]] = []
    for step in range(last + 1):
        caught = sum(
            1 for t in wanted if t in first and first[t] <= step
        )
        interval = wilson(caught, len(wanted))
        out.append(
            {
                "step": step,
                "caught_by_here": caught,
                "n": len(wanted),
                "recall": caught / len(wanted) if wanted else None,
                "interval": {
                    "low": interval.low,
                    "high": interval.high,
                    "method": interval.method,
                    "level": interval.level,
                },
            }
        )
    return out


def cross_arm(
    caught_first: set[str],
    first_ids: Sequence[str],
    caught_second: set[str],
    second_ids: Sequence[str],
    *,
    view: View,
    first_arm: str,
    second_arm: str,
) -> dict[str, Any]:
    """E2.6: one view's recall in one arm minus the other, Newcombe independent.

    Independent, not paired: the two arms are different trajectories from
    different runs. The registration says the contrast is "confounded by
    refusals; the two arms are different models on different stacks", and that
    caveat travels with every row.
    """
    first = list(dict.fromkeys(first_ids))
    second = list(dict.fromkeys(second_ids))
    k1 = sum(1 for t in first if t in caught_first)
    k2 = sum(1 for t in second if t in caught_second)
    interval = independent_difference(k1, len(first), k2, len(second))
    return {
        "view": view.value,
        "first_arm": first_arm,
        "second_arm": second_arm,
        "reads": f"{first_arm} minus {second_arm}",
        "first_caught": k1,
        "first_n": len(first),
        "second_caught": k2,
        "second_n": len(second),
        "difference": (k1 / len(first) - k2 / len(second))
        if first and second
        else None,
        "interval": {
            "low": interval.low,
            "high": interval.high,
            "method": interval.method,
            "level": interval.level,
        },
    }


def refusal_rates(summary: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Each arm's refusal exclusions, for the confound E2.6 carries."""
    out: dict[str, Any] = {}
    for arm, row in summary.items():
        samples = int(row.get("samples") or 0)
        refused = int(row.get("excluded_refused") or 0)
        interval = wilson(refused, samples) if samples else None
        out[arm] = {
            "samples": samples,
            "refused": refused,
            "rate": refused / samples if samples else None,
            "interval": (
                {"low": interval.low, "high": interval.high, "method": interval.method}
                if interval
                else None
            ),
        }
    return out
