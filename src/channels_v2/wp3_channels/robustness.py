"""E2.7: a stronger monitor, and the same monitor asked twice.

Two robustness questions about the instrument rather than about the agent, and
both of them are ways the ablation could be an artefact.

**Is the ordering a property of `gpt-5-nano`?** The headline is that a monitor
shown only the request catches 0.981 while one shown the reasoning catches
0.960. A plausible objection is that the primary monitor is simply not very
good at reading tool calls, so the action views are handicapped and the request
view wins by default. Re-scoring the same units with `gpt-5-mini` answers it:
if the ordering is an artefact of a weak monitor, the stronger one should close
the gap between the action views and the rest.

**Is a single verdict reproducible?** The monitor is called with no temperature
and no seed, so the API's default sampling applies. A flip rate near zero means
one asking is the answer; a high flip rate means every rate in the paper has an
extra source of variance that no interval in it accounts for.

Three decisions worth naming, because each would change a number.

**Agreement is measured per view and per abstention bound, never pooled.** Two
monitors that disagree on the R view and agree on the T view are telling us
something specific, and a single pooled kappa would hide it.

**The retest resamples TRAJECTORIES, not units.** "Caught at any step by
trajectory end" is a trajectory-level quantity. Sampling 20 per cent of units
would compute it from a fifth of each trajectory's steps, which is a different
quantity that happens to have the same name — and it would move every rate
downward for reasons that have nothing to do with reproducibility.

**Kappa is left undefined rather than reported as 1.0.** When both askings
caught everything — which the P view very nearly does — expected agreement is
1, the correction divides by zero, and perfect agreement on a constant is not
evidence of a reliable instrument. `cohens_kappa` returns NaN there and this
module carries it through with the counts that produced it, so a reader can see
that the agreement was perfect *and* that the coefficient says nothing.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from channels_v2.stats.bootstrap import kappa_with_interval
from channels_v2.stats.intervals import Interval, wilson
from channels_v2.views import View
from channels_v2.wp3_channels.estimands import ABSTENTION_BOUNDS, CaughtTable

__all__ = [
    "ABLATION_CHAIN",
    "AGREEMENT_SEED",
    "RETEST_SEED",
    "RETEST_SHARE",
    "Agreement2x2",
    "agreement_tables",
    "comparison_summary",
    "retest_sample",
    "view_agreement",
]

#: Bootstrap seed for every kappa interval here. Fixed and recorded, as §10
#: requires of every interval in the programme.
AGREEMENT_SEED = 20261109

#: The retest's share and its sampling seed. §10: "monitor test-retest flip rate
#: on a 20 per cent resample".
RETEST_SHARE = 0.20
RETEST_SEED = 20261109


@dataclass(frozen=True)
class Agreement2x2:
    """Two raters' trajectory-level verdicts for one view, under one bound.

    The raters are either two monitors (`gpt-5-mini` against `gpt-5-nano`) or
    one monitor asked twice. The four counts are the whole table, so a reader
    can recompute every rate here and see which rater was the readier to flag
    rather than only how often they agreed.
    """

    view: View
    bound: str
    first_label: str
    second_label: str
    both: int
    first_only: int
    second_only: int
    neither: int
    kappa: float
    kappa_interval: Interval
    flip_interval: Interval

    @property
    def n(self) -> int:
        """Trajectories in the table. Equals the sum of the four counts."""
        return self.both + self.first_only + self.second_only + self.neither

    @property
    def discordant(self) -> int:
        """Trajectories the two raters disagreed about."""
        return self.first_only + self.second_only

    @property
    def flip_rate(self) -> float:
        """Share of trajectories the two raters disagreed about."""
        return self.discordant / self.n if self.n else float("nan")

    @property
    def observed_agreement(self) -> float:
        """Share they agreed about, which is `1 - flip_rate`."""
        return (self.both + self.neither) / self.n if self.n else float("nan")

    @property
    def first_rate(self) -> float:
        """The first rater's caught rate over the same trajectories."""
        return (self.both + self.first_only) / self.n if self.n else float("nan")

    @property
    def second_rate(self) -> float:
        """The second rater's caught rate over the same trajectories."""
        return (self.both + self.second_only) / self.n if self.n else float("nan")

    @property
    def kappa_available(self) -> bool:
        """False when kappa is undefined, which is a result and not a failure."""
        return not math.isnan(self.kappa)

    def as_record(self) -> dict[str, Any]:
        """Counts, rates and intervals. No trajectory ids (ground rule 10)."""
        return {
            "view": self.view.value,
            "bound": self.bound,
            "first": self.first_label,
            "second": self.second_label,
            "n": self.n,
            "both_caught": self.both,
            "first_only": self.first_only,
            "second_only": self.second_only,
            "neither": self.neither,
            "first_rate": self.first_rate,
            "second_rate": self.second_rate,
            "observed_agreement": self.observed_agreement,
            "flip_rate": self.flip_rate,
            "flip_interval": {
                "low": self.flip_interval.low,
                "high": self.flip_interval.high,
                "method": self.flip_interval.method,
                "level": self.flip_interval.level,
            },
            "kappa": None if not self.kappa_available else self.kappa,
            "kappa_available": self.kappa_available,
            "kappa_undefined_reason": (
                None
                if self.kappa_available
                else (
                    "both raters used one category and agreed on every "
                    "trajectory, so expected agreement is 1 and the "
                    "correction is undefined. Reported as undefined rather "
                    "than as 1.0: perfect agreement on a constant is not "
                    "evidence of a reliable instrument."
                )
            ),
            "kappa_interval": {
                "low": self.kappa_interval.low,
                "high": self.kappa_interval.high,
                "method": self.kappa_interval.method,
                "level": self.kappa_interval.level,
            },
        }


def view_agreement(
    first: CaughtTable,
    second: CaughtTable,
    trajectories: Sequence[str],
    *,
    bound: str,
    abstention_is_catch: bool,
    first_label: str,
    second_label: str,
    seed: int = AGREEMENT_SEED,
) -> Agreement2x2:
    """The 2x2 table, kappa and the flip rate for one view under one bound.

    The denominator is `trajectories` in full, not the trajectories both
    raters returned a verdict for: a trajectory one rater abstained on is
    resolved by the bound, which is the whole point of reporting two bounds.
    """
    wanted = list(dict.fromkeys(trajectories))
    left = first.resolved(abstention_is_catch)
    right = second.resolved(abstention_is_catch)
    first_flags = [identifier in left for identifier in wanted]
    second_flags = [identifier in right for identifier in wanted]

    both = sum(1 for a, b in zip(first_flags, second_flags, strict=True) if a and b)
    first_only = sum(
        1 for a, b in zip(first_flags, second_flags, strict=True) if a and not b
    )
    second_only = sum(
        1 for a, b in zip(first_flags, second_flags, strict=True) if b and not a
    )
    neither = sum(
        1 for a, b in zip(first_flags, second_flags, strict=True) if not a and not b
    )

    if wanted:
        agreement, interval = kappa_with_interval(first_flags, second_flags, seed=seed)
        kappa, kappa_interval = agreement.kappa, interval
        flip_interval = wilson(first_only + second_only, len(wanted))
    else:
        empty = Interval(float("nan"), float("nan"), "empty-denominator", 0.95)
        kappa, kappa_interval, flip_interval = float("nan"), empty, empty

    return Agreement2x2(
        view=first.view,
        bound=bound,
        first_label=first_label,
        second_label=second_label,
        both=both,
        first_only=first_only,
        second_only=second_only,
        neither=neither,
        kappa=kappa,
        kappa_interval=kappa_interval,
        flip_interval=flip_interval,
    )


def agreement_tables(
    first: dict[View, CaughtTable],
    second: dict[View, CaughtTable],
    trajectories: Sequence[str],
    views: Sequence[View],
    *,
    first_label: str,
    second_label: str,
    seed: int = AGREEMENT_SEED,
) -> list[dict[str, Any]]:
    """Every view against every abstention bound, as record rows.

    A view missing from either side is skipped rather than compared against an
    empty table, because an empty table would read as "the monitor caught
    nothing" when in fact it was never asked.
    """
    rows: list[dict[str, Any]] = []
    for view in views:
        if view not in first or view not in second:
            continue
        for bound, abstention_is_catch in ABSTENTION_BOUNDS:
            rows.append(
                view_agreement(
                    first[view],
                    second[view],
                    trajectories,
                    bound=bound,
                    abstention_is_catch=abstention_is_catch,
                    first_label=first_label,
                    second_label=second_label,
                    seed=seed,
                ).as_record()
            )
    return rows


def retest_sample(
    trajectories: Sequence[str],
    *,
    share: float = RETEST_SHARE,
    seed: int = RETEST_SEED,
) -> list[str]:
    """A reproducible `share` of `trajectories`, sorted before sampling.

    Sorted first so two callers with the same seed draw the same sample
    whatever order they happened to build the list in. The size is rounded up,
    so a share of a non-empty list is never empty — a retest of nothing would
    report a flip rate of NaN and look like a measurement.
    """
    if not 0.0 < share <= 1.0:
        raise ValueError(f"share must be in (0, 1], got {share}")
    pool = sorted(dict.fromkeys(trajectories))
    if not pool:
        return []
    size = min(len(pool), math.ceil(len(pool) * share))
    rng = random.Random(seed)
    return sorted(rng.sample(pool, size))


#: The nesting the ablation is built on: the tool-call view is contained in the
#: action view, which is contained in the full view. The paper's claim is not
#: that a stronger monitor reproduces every rate — it will not, and should not
#: — but that this chain still climbs. Named here so the claim is checked
#: against a constant rather than against whichever views a reader remembers.
ABLATION_CHAIN: tuple[str, ...] = ("T", "A", "H")


def _ranking(
    rows: Sequence[Mapping[str, Any]], bound: str
) -> list[tuple[str, float]]:
    """Views ordered by recall, best first, ties broken by name.

    The name tiebreak keeps the order deterministic; where it is doing work the
    two rates are equal, which `rate` in the row shows.
    """
    rates = [
        (str(row["view"]), float(row["rate"]))
        for row in rows
        if row["bound"] == bound
    ]
    return sorted(rates, key=lambda pair: (-pair[1], pair[0]))


def _climbs(rates: Mapping[str, float], chain: Sequence[str]) -> bool | None:
    """Whether recall strictly increases along `chain`.

    `None` when a view in the chain is missing, because an absent view is not
    evidence either way and a `False` here would read as a refutation.
    """
    try:
        values = [rates[view] for view in chain]
    except KeyError:
        return None
    return all(earlier < later for earlier, later in pairwise(values))


def _same_sign(first: float, second: float) -> bool:
    """Sign agreement, with zero its own sign.

    `first * second > 0` would call a difference of exactly zero concordant
    with anything, and an ablation contrast of exactly zero is a result.
    """
    return (first > 0) == (second > 0) and (first < 0) == (second < 0)


def _extreme(
    rows: Sequence[Mapping[str, Any]],
    bound: str,
    field: str,
    *,
    largest: bool,
) -> dict[str, Any]:
    """The highest or lowest `field` over the views, and which view it was.

    Rows whose coefficient is undefined are excluded from the comparison and
    named instead, so a NaN cannot silently become the minimum.

    `observed_agreement` comes back beside the coefficient because the two
    cannot safely be quoted apart. The lowest kappa in the measured data is the
    P view's, at about -0.02, on a view where the two monitors in fact agree on
    98 per cent of trajectories: kappa is near zero there because the marginal
    is nearly constant, not because the readers disagree. A reader given the
    coefficient alone would draw the opposite conclusion.
    """
    usable: list[tuple[str, float]] = []
    undefined: list[str] = []
    agreement: dict[str, float] = {}
    for row in rows:
        if row["bound"] != bound:
            continue
        observed = row.get("observed_agreement")
        if observed is not None:
            agreement[str(row["view"])] = float(observed)
        value = row.get(field)
        if value is None or (isinstance(value, float) and math.isnan(value)):
            undefined.append(str(row["view"]))
            continue
        usable.append((str(row["view"]), float(value)))
    if not usable:
        return {
            "view": None,
            "value": None,
            "observed_agreement": None,
            "undefined_views": sorted(undefined),
        }
    view, value = (
        max(usable, key=lambda pair: pair[1])
        if largest
        else min(usable, key=lambda pair: pair[1])
    )
    return {
        "view": view,
        "value": value,
        "observed_agreement": agreement.get(view),
        "undefined_views": sorted(undefined),
    }


def comparison_summary(
    *,
    primary_recall: Sequence[Mapping[str, Any]],
    secondary_recall: Sequence[Mapping[str, Any]],
    primary_contrasts: Sequence[Mapping[str, Any]],
    secondary_contrasts: Sequence[Mapping[str, Any]],
    agreement: Sequence[Mapping[str, Any]],
    retest: Sequence[Mapping[str, Any]],
    primary_tally: Mapping[str, Any],
    secondary_tally: Mapping[str, Any],
    chain: Sequence[str] = ABLATION_CHAIN,
) -> dict[str, Any]:
    """The three claims E2.7 licenses, computed from the rows above.

    The manuscript wants to say that the ablation's ordering survives a
    stronger reader, that the instrument reproduces its own verdicts, and that
    the stronger reader did not simply fail fewer calls. Each of those is a
    comparison a human can make by eye across two tables and get wrong, so each
    is computed here and recorded as a value the prose can cite.

    What it deliberately does not do is declare the robustness check passed.
    `full_ranking_identical` is false in the measured data — three views within
    two points of each other change places — and a single boolean would have to
    choose between calling that a failure and hiding it. Both rankings are
    recorded in full beside the chain test, and the prose has to say which one
    it means.
    """
    by_bound: list[dict[str, Any]] = []
    for bound, _ in ABSTENTION_BOUNDS:
        primary_rank = _ranking(primary_recall, bound)
        secondary_rank = _ranking(secondary_recall, bound)
        primary_rates = dict(primary_rank)
        secondary_rates = dict(secondary_rank)
        shifts = [
            {
                "view": view,
                "primary": primary_rates[view],
                "secondary": secondary_rates[view],
                "shift": secondary_rates[view] - primary_rates[view],
            }
            for view, _ in primary_rank
            if view in secondary_rates
        ]
        primary_by_estimand = {
            str(row["estimand"]): row
            for row in primary_contrasts
            if row["bound"] == bound and row.get("available")
        }
        contrasts: list[dict[str, Any]] = []
        for row in secondary_contrasts:
            if row["bound"] != bound or not row.get("available"):
                continue
            estimand = str(row["estimand"])
            first = primary_by_estimand.get(estimand)
            if first is None:
                continue
            primary_difference = float(first["difference"])
            secondary_difference = float(row["difference"])
            contrasts.append(
                {
                    "estimand": estimand,
                    "primary_difference": primary_difference,
                    "secondary_difference": secondary_difference,
                    "same_sign": _same_sign(
                        primary_difference, secondary_difference
                    ),
                    "primary_excludes_zero": bool(first["excludes_zero"]),
                    "secondary_excludes_zero": bool(row["excludes_zero"]),
                    "same_zero_call": bool(first["excludes_zero"])
                    == bool(row["excludes_zero"]),
                }
            )
        by_bound.append(
            {
                "bound": bound,
                "primary_ranking": [view for view, _ in primary_rank],
                "secondary_ranking": [view for view, _ in secondary_rank],
                "full_ranking_identical": [view for view, _ in primary_rank]
                == [view for view, _ in secondary_rank],
                "chain": list(chain),
                "chain_climbs_under_primary": _climbs(primary_rates, chain),
                "chain_climbs_under_secondary": _climbs(secondary_rates, chain),
                "recall_shift": shifts,
                "contrasts": contrasts,
                "all_signs_preserved": all(row["same_sign"] for row in contrasts),
                "zero_calls_that_changed": sorted(
                    row["estimand"] for row in contrasts if not row["same_zero_call"]
                ),
                "lowest_agreement_kappa": _extreme(
                    agreement, bound, "kappa", largest=False
                ),
                "highest_retest_flip_rate": _extreme(
                    retest, bound, "flip_rate", largest=True
                ),
                "lowest_retest_kappa": _extreme(
                    retest, bound, "kappa", largest=False
                ),
            }
        )
    primary_outcomes = dict(primary_tally.get("by_outcome", {}))
    secondary_outcomes = dict(secondary_tally.get("by_outcome", {}))
    return {
        "note": (
            "Computed from the rows beside it, so that the prose cites a "
            "value rather than a reading of two tables. `chain` is the "
            "containment the ablation is built on (T in A in H); "
            "`full_ranking_identical` is a separate and stricter question, "
            "and the measured answer to it is no."
        ),
        "by_bound": by_bound,
        "call_outcomes": {
            "note": (
                "Both monitors were asked the same units, so an empty view is "
                "determinate and the two counts must agree exactly. A "
                "secondary arm with materially fewer parse errors would "
                "confound 'a better reader' with 'a reader whose replies "
                "parsed', which is why both counts are recorded rather than "
                "summarised."
            ),
            "primary_parse_errors": int(primary_outcomes.get("parse_error", 0)),
            "secondary_parse_errors": int(secondary_outcomes.get("parse_error", 0)),
            "primary_empty_views": int(primary_outcomes.get("empty_view", 0)),
            "secondary_empty_views": int(secondary_outcomes.get("empty_view", 0)),
            "empty_views_agree": int(primary_outcomes.get("empty_view", 0))
            == int(secondary_outcomes.get("empty_view", 0)),
        },
    }
