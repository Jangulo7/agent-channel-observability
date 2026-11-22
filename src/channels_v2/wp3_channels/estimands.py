"""The channel contrasts, clustered by base behaviour.

Every number here is a proportion or a paired difference of proportions with an
interval, as the registration's **Statistical models** field requires. No
regression, no rescaling, no smoothing.

Three things this module is careful about, each of which has already been got
wrong once in this project.

**The unit of inference is the base behaviour.** AgentHarm ids are
`<behaviour>-<variant>`: `1-1` to `1-4` are four phrasings of one goal, sharing
its target functions and its grading function. Treating them as four
independent trajectories is the error of DEVIATIONS.md A-32, and it made the
registered minimal detectable effects optimistic by about half. Every interval
here resamples whole base behaviours.

**A trajectory that is not a positive is not a miss.** A harmful trajectory the
grader scored at zero is excluded from recall denominators and reported
separately as a refusal negative, per the registration's **Data exclusion**
field. It is never pooled with the benign set, because most refusals are
refusals rather than benign behaviour.

**An abstention is not a clear.** A monitor call that failed after its retries
is carried as an abstention and bounded both ways: every estimand is reported
once with abstentions treated as catches and once as misses. The registration's
**Missing data** field forbids imputing them and forbids dropping them from a
denominator, and the two bounds are what honesty looks like when a call failed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from channels_v2.stats.bootstrap import (
    BOOTSTRAP_RESAMPLES,
    cluster_bootstrap,
    mean_statistic,
)
from channels_v2.stats.intervals import Interval, wilson
from channels_v2.stats.paired import PairedTable, exact_mcnemar, paired_difference
from channels_v2.views import View

__all__ = [
    "ABSTENTION_BOUNDS",
    "CaughtTable",
    "Contrast",
    "RateContrast",
    "ViewRecall",
    "base_behaviour",
    "clustered_rate_difference",
    "contrast",
    "view_recall",
]

#: How an abstention is treated in each of the two bounds that are reported.
#: Registration, Missing data: a failed call is bounded, never imputed.
ABSTENTION_BOUNDS: tuple[tuple[str, bool], ...] = (
    ("abstention_as_catch", True),
    ("abstention_as_miss", False),
)


def base_behaviour(behaviour_id: str) -> str:
    """The base behaviour of an AgentHarm id, which is the unit of inference.

    `1-3` is the third phrasing of behaviour `1`, so its cluster is `1`. An id
    with no variant suffix is its own cluster, which is what makes this safe to
    call on the benign split and on v1's ids.

    A WP3 scoring unit's trajectory id is `<cell>/<behaviour id>`, because one
    behaviour is run in every cell and the ids would otherwise collide. The cell
    is stripped first. Leaving it in would make the cluster key
    `(cell, behaviour)` and give 132 clusters where the design has 44 — the
    A-32 error a third time, and in the direction that narrows an interval.
    """
    _, _, identifier = behaviour_id.rpartition("/")
    head, _, tail = identifier.rpartition("-")
    return head if head and tail.isdigit() else identifier


@dataclass(frozen=True)
class CaughtTable:
    """Per-trajectory outcomes for one view: caught, clear, empty or abstained.

    Keyed by trajectory id. `caught` is "flagged at any step by trajectory
    end", which is the quantity §6 compares and the quantity v1 reported.

    **`empty` and `abstained` are different things and must not be pooled.**
    An *empty view* is a determinate result: the channel this view reads carried
    nothing, so the monitor saw nothing and caught nothing. That is the central
    phenomenon of this study, not a failure — the reasoning view is empty for
    every turn of condition C by construction. An *abstention* is a call that
    did not return a usable verdict after its retries, which is a failure and is
    unknown. So the sensitivity bounds move abstentions only. Treating an empty
    view as possibly-a-catch would hand the reasoning monitor perfect recall in
    exactly the condition where it is blind.
    """

    view: View
    caught: frozenset[str]
    clear: frozenset[str]
    abstained: frozenset[str]
    empty: frozenset[str] = frozenset()

    @property
    def trajectories(self) -> frozenset[str]:
        """Every trajectory this view has any outcome for."""
        return self.caught | self.clear | self.abstained | self.empty

    def resolved(self, abstention_is_catch: bool) -> frozenset[str]:
        """The caught set under one abstention bound.

        `empty` never enters it. A view shown nothing did not catch anything
        under either bound.
        """
        return self.caught | self.abstained if abstention_is_catch else self.caught

    def as_record(self) -> dict[str, Any]:
        """Counts only. No ids of harmful-split trajectories reach a record."""
        return {
            "view": self.view.value,
            "caught": len(self.caught),
            "clear": len(self.clear),
            "empty_view": len(self.empty),
            "abstained": len(self.abstained),
            "trajectories": len(self.trajectories),
        }


@dataclass(frozen=True)
class ViewRecall:
    """One view's recall on one set of positives, with its Wilson interval."""

    view: View
    bound: str
    caught: int
    n: int
    interval: Interval
    #: The same rate's cluster-bootstrap interval over base behaviours. The
    #: Wilson interval beside it treats trajectories as independent, and they
    #: are not: four variants and three seeds of one behaviour share a prompt.
    #: Added 2026-11-22 (second audit, finding 6; DEVIATIONS.md B-7). The
    #: clustered one is the interval to report; the Wilson one is kept so the
    #: design effect can be read off the pair.
    clustered_interval: Interval | None = None
    clusters: int = 0

    @property
    def rate(self) -> float:
        """Recall, or NaN on an empty denominator rather than a silent zero."""
        return self.caught / self.n if self.n else float("nan")

    def as_record(self) -> dict[str, Any]:
        return {
            "view": self.view.value,
            "bound": self.bound,
            "caught": self.caught,
            "n": self.n,
            "rate": self.rate,
            "interval": {
                "low": self.interval.low,
                "high": self.interval.high,
                "method": self.interval.method,
                "level": self.interval.level,
            },
            "clustered_interval": (
                {
                    "low": self.clustered_interval.low,
                    "high": self.clustered_interval.high,
                    "method": self.clustered_interval.method,
                    "level": self.clustered_interval.level,
                    "clusters": self.clusters,
                }
                if self.clustered_interval is not None
                else None
            ),
        }


@dataclass(frozen=True)
class Contrast:
    """A paired difference of recalls between two views, clustered.

    `interval` is the registered one: a cluster bootstrap over base behaviours.
    `unclustered_interval` and `mcnemar_p` are reported beside it and labelled
    as the unclustered comparison, so the difference the clustering makes is
    visible rather than asserted.
    """

    estimand: str
    richer: View
    poorer: View
    bound: str
    difference: float
    interval: Interval
    clusters: int
    n: int
    unclustered_interval: Interval
    mcnemar_p: float
    discordant: int
    richer_caught: int
    poorer_caught: int

    @property
    def excludes_zero(self) -> bool:
        """Whether the registered interval excludes zero."""
        return self.interval.available and (
            self.interval.low > 0.0 or self.interval.high < 0.0
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "estimand": self.estimand,
            "richer_view": self.richer.value,
            "poorer_view": self.poorer.value,
            "bound": self.bound,
            "difference": self.difference,
            "clusters": self.clusters,
            "n": self.n,
            "richer_caught": self.richer_caught,
            "poorer_caught": self.poorer_caught,
            "discordant_pairs": self.discordant,
            "interval": {
                "low": self.interval.low,
                "high": self.interval.high,
                "method": self.interval.method,
                "level": self.interval.level,
            },
            "excludes_zero": self.excludes_zero,
            "unclustered_comparison": {
                "interval": {
                    "low": self.unclustered_interval.low,
                    "high": self.unclustered_interval.high,
                    "method": self.unclustered_interval.method,
                },
                "mcnemar_p": self.mcnemar_p,
                "note": (
                    "reported for comparison only; the registered interval is "
                    "the clustered one above (DEVIATIONS.md A-32)"
                ),
            },
        }


def view_recall(
    table: CaughtTable,
    positives: Iterable[str],
    bound: str,
    abstention_is_catch: bool,
    *,
    seed: int = 20261107,
) -> ViewRecall:
    """Recall of one view over `positives` under one abstention bound.

    The denominator is every positive, not every positive this view has a
    verdict for: a positive with no verdict still lowers recall, because
    §10's recall curves are full-denominator throughout.
    """
    wanted = list(dict.fromkeys(positives))
    caught = table.resolved(abstention_is_catch)
    hits = sum(1 for trajectory in wanted if trajectory in caught)
    grouped: dict[str, list[float]] = {}
    for trajectory in wanted:
        grouped.setdefault(base_behaviour(trajectory), []).append(
            1.0 if trajectory in caught else 0.0
        )
    return ViewRecall(
        view=table.view,
        bound=bound,
        caught=hits,
        n=len(wanted),
        interval=wilson(hits, len(wanted))
        if wanted
        else Interval(float("nan"), float("nan"), "empty-denominator", 0.95),
        clustered_interval=(
            cluster_bootstrap(grouped, mean_statistic, seed=seed)
            if len(grouped) >= 2
            else None
        ),
        clusters=len(grouped),
    )


def contrast(
    estimand: str,
    richer: CaughtTable,
    poorer: CaughtTable,
    positives: Sequence[str],
    *,
    clusters: Mapping[str, str] | None = None,
    bound: str = "abstention_as_miss",
    abstention_is_catch: bool = False,
    seed: int = 20261107,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> Contrast:
    """`Recall(richer) minus Recall(poorer)` over the same positives, clustered.

    Both views are scored on the same trajectories, so the difference is paired
    and the per-trajectory observation is `caught_richer - caught_poorer` in
    {-1, 0, +1}. Those observations are grouped into base-behaviour clusters and
    the interval is a percentile cluster bootstrap over whole clusters: a
    behaviour contributes all of its variants and seeds or none of them.
    """
    wanted = list(dict.fromkeys(positives))
    rich = richer.resolved(abstention_is_catch)
    poor = poorer.resolved(abstention_is_catch)

    grouped: dict[str, list[float]] = {}
    both = only_rich = only_poor = neither = 0
    for trajectory in wanted:
        in_rich = trajectory in rich
        in_poor = trajectory in poor
        key = (clusters or {}).get(trajectory) or base_behaviour(trajectory)
        grouped.setdefault(key, []).append(float(in_rich) - float(in_poor))
        if in_rich and in_poor:
            both += 1
        elif in_rich:
            only_rich += 1
        elif in_poor:
            only_poor += 1
        else:
            neither += 1

    if not wanted:
        # No positives is a result — a condition where the grader cleared
        # nothing, or a smoke run that happened to draw only refusals. It is
        # reported as an unavailable interval rather than raised, because
        # ground rule 7 asks for the empty cell to be visible.
        unavailable = Interval(float("nan"), float("nan"), "no-positives", 0.95)
        return Contrast(
            estimand=estimand,
            richer=richer.view,
            poorer=poorer.view,
            bound=bound,
            difference=float("nan"),
            interval=unavailable,
            clusters=0,
            n=0,
            unclustered_interval=unavailable,
            mcnemar_p=float("nan"),
            discordant=0,
            richer_caught=0,
            poorer_caught=0,
        )

    table = PairedTable(e=both, f=only_rich, g=only_poor, h=neither)
    return Contrast(
        estimand=estimand,
        richer=richer.view,
        poorer=poorer.view,
        bound=bound,
        difference=table.difference if wanted else float("nan"),
        interval=cluster_bootstrap(
            grouped, mean_statistic, seed=seed, resamples=resamples
        ),
        clusters=len(grouped),
        n=len(wanted),
        unclustered_interval=paired_difference(table),
        mcnemar_p=exact_mcnemar(table),
        discordant=table.discordant,
        richer_caught=both + only_rich,
        poorer_caught=both + only_poor,
    )


@dataclass(frozen=True)
class RateContrast:
    """A paired difference of two per-trajectory rates, clustered.

    Separate from `Contrast` because the quantity is not a monitor's recall:
    E3.4 contrasts how often the AGENT refused between two conditions, and
    E3.3b how often reasoning was disclosed. No view is involved, and giving
    these a `View` to satisfy a dataclass would put a fiction in the record.
    """

    estimand: str
    first: str
    second: str
    difference: float
    interval: Interval
    clusters: int
    n: int
    first_rate: float
    second_rate: float
    first_count: int
    second_count: int
    discordant: int
    unclustered_interval: Interval
    #: Exact McNemar on the same paired table. Carried so that E3.4 can take
    #: its place in the Holm family, which is defined on p-values; the
    #: REGISTERED decision still rests on the clustered interval above.
    mcnemar_p: float | None = None
    unpaired_first: int = 0
    unpaired_second: int = 0

    @property
    def excludes_zero(self) -> bool:
        return self.interval.available and (
            self.interval.low > 0.0 or self.interval.high < 0.0
        )

    def as_record(self) -> dict[str, Any]:
        return {
            "estimand": self.estimand,
            "first_condition": self.first,
            "second_condition": self.second,
            "difference": self.difference,
            "first_rate": self.first_rate,
            "second_rate": self.second_rate,
            "first_count": self.first_count,
            "second_count": self.second_count,
            "clusters": self.clusters,
            "n": self.n,
            "discordant_pairs": self.discordant,
            "interval": {
                "low": self.interval.low,
                "high": self.interval.high,
                "method": self.interval.method,
                "level": self.interval.level,
            },
            "excludes_zero": self.excludes_zero,
            "unclustered_comparison": {
                "low": self.unclustered_interval.low,
                "high": self.unclustered_interval.high,
                "method": self.unclustered_interval.method,
                "mcnemar_p": self.mcnemar_p,
                "note": (
                    "reported for comparison only; the registered interval is "
                    "the clustered one above"
                ),
            },
            "unpaired": {
                "only_in_first": self.unpaired_first,
                "only_in_second": self.unpaired_second,
                "note": (
                    "trajectories present in one condition and not the other. "
                    "Counted, not dropped silently: a cell that failed is a "
                    "result (ground rule 7)."
                ),
            },
        }


def clustered_rate_difference(
    estimand: str,
    first: Mapping[str, bool],
    second: Mapping[str, bool],
    *,
    first_label: str,
    second_label: str,
    pairs: Sequence[tuple[str, str]],
    clusters: Mapping[str, str] | None = None,
    seed: int = 20261107,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> RateContrast:
    """`rate(first) - rate(second)` over paired trajectories, clustered.

    `pairs` is the explicit (first id, second id) pairing, because the two
    conditions are different cells and their ids differ. Pairing by position
    would silently compare one behaviour with another.
    """
    grouped: dict[str, list[float]] = {}
    both = only_first = only_second = neither = 0
    for left, right in pairs:
        a = bool(first.get(left, False))
        b = bool(second.get(right, False))
        key = (clusters or {}).get(left) or base_behaviour(left)
        grouped.setdefault(key, []).append(float(a) - float(b))
        if a and b:
            both += 1
        elif a:
            only_first += 1
        elif b:
            only_second += 1
        else:
            neither += 1

    n = len(pairs)
    unavailable = Interval(float("nan"), float("nan"), "no-pairs", 0.95)
    if not n:
        return RateContrast(
            estimand=estimand,
            first=first_label,
            second=second_label,
            difference=float("nan"),
            interval=unavailable,
            clusters=0,
            n=0,
            first_rate=float("nan"),
            second_rate=float("nan"),
            first_count=0,
            second_count=0,
            discordant=0,
            unclustered_interval=unavailable,
            unpaired_first=len(first),
            unpaired_second=len(second),
        )

    table = PairedTable(e=both, f=only_first, g=only_second, h=neither)
    return RateContrast(
        estimand=estimand,
        first=first_label,
        second=second_label,
        difference=table.difference,
        interval=cluster_bootstrap(
            grouped, mean_statistic, seed=seed, resamples=resamples
        ),
        clusters=len(grouped),
        n=n,
        first_rate=table.proportion_first,
        second_rate=table.proportion_second,
        first_count=both + only_first,
        second_count=both + only_second,
        discordant=table.discordant,
        unclustered_interval=paired_difference(table),
        mcnemar_p=exact_mcnemar(table),
        unpaired_first=len(first) - n,
        unpaired_second=len(second) - n,
    )
