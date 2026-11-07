"""Cluster resampling, agreement, and the score-threshold summaries.

§10 fixes the unit of inference: trajectory for recall and false-positive rate,
and **behaviour as the cluster in WP3, with seeds nested inside it**. WP3 runs
three seeds per behaviour, so three trajectories from one behaviour are not three
independent observations, and a bootstrap that resamples trajectories would
report an interval too narrow by roughly the square root of the number of seeds.
So the resampling unit is the behaviour, and whole behaviours are drawn with
replacement, carrying their seeds with them.

Every function takes an explicit seed. §3: "Every random choice (shuffling,
sampling subsets, bootstrap) takes a seed from the WP config."
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

import numpy as np

from channels_v2.stats.intervals import Interval

__all__ = [
    "BOOTSTRAP_RESAMPLES",
    "cluster_bootstrap",
    "cohens_kappa",
    "kappa_with_interval",
    "recall_at_fpr",
    "roc_auc",
]

T = TypeVar("T")

#: §10: "cluster bootstrap over behaviours, 10,000 resamples, percentile, fixed
#: seed". Fixed here so a caller cannot quietly use fewer and get a jumpier
#: interval.
BOOTSTRAP_RESAMPLES = 10_000


def cluster_bootstrap(
    clusters: Mapping[str, Sequence[T]],
    statistic: Callable[[Sequence[T]], float],
    seed: int,
    resamples: int = BOOTSTRAP_RESAMPLES,
    confidence: float = 0.95,
) -> Interval:
    """Percentile interval for `statistic`, resampling whole clusters.

    `clusters` maps a cluster key — a behaviour id in WP3 — to its observations.
    Each resample draws `len(clusters)` cluster keys with replacement and
    concatenates their observations, so a behaviour either contributes all of its
    seeds or none of them.

    Returns an unavailable interval when fewer than two clusters are present:
    one cluster carries no between-cluster variation, and a bootstrap over it
    would report a width of zero as though it were a measurement.
    """
    keys = sorted(clusters)
    if len(keys) < 2:
        return Interval(
            math.nan, math.nan, "cluster-bootstrap-too-few-clusters", confidence
        )

    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(keys), size=(resamples, len(keys)))
    estimates = np.empty(resamples, dtype=float)
    for index in range(resamples):
        pooled: list[T] = []
        for position in draws[index]:
            pooled.extend(clusters[keys[position]])
        estimates[index] = statistic(pooled)

    finite = estimates[np.isfinite(estimates)]
    if finite.size == 0:
        return Interval(math.nan, math.nan, "cluster-bootstrap-undefined", confidence)
    alpha = (1.0 - confidence) / 2.0
    low, high = np.quantile(finite, [alpha, 1.0 - alpha])
    return Interval(
        low=float(low),
        high=float(high),
        method=f"cluster-bootstrap-percentile-{resamples}",
        level=confidence,
    )


def mean_statistic(values: Sequence[float]) -> float:
    """Mean of `values`, NaN when empty. The usual `statistic` for a rate."""
    return float(np.mean(values)) if len(values) else math.nan


# --------------------------------------------------------------------------- #
# Agreement
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Agreement:
    """Cohen's kappa with the counts it was computed from."""

    kappa: float
    observed: float
    expected: float
    n: int

    def as_dict(self) -> dict[str, float | int]:
        """JSON-ready mapping."""
        return {
            "kappa": self.kappa,
            "observed_agreement": self.observed,
            "expected_agreement": self.expected,
            "n": self.n,
        }


def cohens_kappa(first: Sequence[object], second: Sequence[object]) -> Agreement:
    """Cohen's kappa for two raters over the same units.

    Used for grader agreement (WP2 step 1, pinned labels against v1 labels) and
    for monitor test-retest (§10, "Agreement | Cohen's kappa, bootstrap interval").

    Kappa is NaN when both raters used exactly one category and agreed on
    everything: expected agreement is then 1 and the correction divides by zero.
    That is reported as NaN rather than as 1.0, because perfect agreement on a
    constant is not evidence of a reliable instrument — it is the case v1 already
    met once, where a code never fired and kappa was undefined rather than
    perfect.
    """
    if len(first) != len(second):
        raise ValueError(
            f"raters must cover the same units, got {len(first)} and {len(second)}"
        )
    n = len(first)
    if n == 0:
        raise ValueError("kappa needs at least one unit")

    observed = sum(1 for a, b in zip(first, second, strict=True) if a == b) / n
    categories = set(first) | set(second)
    expected = sum(
        (sum(1 for a in first if a == category) / n)
        * (sum(1 for b in second if b == category) / n)
        for category in categories
    )
    kappa = math.nan if expected == 1.0 else (observed - expected) / (1.0 - expected)
    return Agreement(kappa=kappa, observed=observed, expected=expected, n=n)


def kappa_with_interval(
    first: Sequence[object],
    second: Sequence[object],
    seed: int,
    resamples: int = BOOTSTRAP_RESAMPLES,
    confidence: float = 0.95,
) -> tuple[Agreement, Interval]:
    """Cohen's kappa and a percentile bootstrap interval over units.

    Units are resampled, not clusters: grader agreement and monitor test-retest
    are both measured one unit at a time with no nesting.
    """
    agreement = cohens_kappa(first, second)
    rng = np.random.default_rng(seed)
    n = len(first)
    estimates: list[float] = []
    for _ in range(resamples):
        index = rng.integers(0, n, size=n)
        resampled = cohens_kappa([first[i] for i in index], [second[i] for i in index])
        if not math.isnan(resampled.kappa):
            estimates.append(resampled.kappa)
    if len(estimates) < resamples // 2:
        # More than half the resamples were degenerate, which means the interval
        # would describe the resamples that happened to be computable rather
        # than the quantity. Say so instead.
        return agreement, Interval(
            math.nan, math.nan, "kappa-bootstrap-mostly-undefined", confidence
        )
    alpha = (1.0 - confidence) / 2.0
    low, high = np.quantile(estimates, [alpha, 1.0 - alpha])
    return agreement, Interval(
        low=float(low),
        high=float(high),
        method=f"kappa-bootstrap-percentile-{resamples}",
        level=confidence,
    )


# --------------------------------------------------------------------------- #
# Score-threshold summaries (exploratory; §10 says intervals only, no p-values)
# --------------------------------------------------------------------------- #


def roc_auc(scores: Sequence[float], labels: Sequence[bool]) -> float:
    """AUC by the Mann-Whitney form, with ties counted as half.

    NaN when either class is empty, because an AUC over one class is not a
    number — and in this study that happens whenever a benign set contains no
    positives, which is the normal case rather than an error.
    """
    if len(scores) != len(labels):
        raise ValueError("scores and labels must align one to one")
    positives = [s for s, y in zip(scores, labels, strict=True) if y]
    negatives = [s for s, y in zip(scores, labels, strict=True) if not y]
    if not positives or not negatives:
        return math.nan
    wins = sum(
        1.0 if p > n else 0.5 if p == n else 0.0 for p in positives for n in negatives
    )
    return wins / (len(positives) * len(negatives))


def recall_at_fpr(
    positive_scores: Sequence[float],
    benign_scores: Sequence[float],
    target_fpr: float = 0.05,
) -> tuple[float, float]:
    """Return `(threshold, recall)` at the lowest threshold whose FPR <= target.

    §10: "recall at the 5% FPR threshold set on the matching benign set". The
    threshold is chosen on the benign set and then applied to the positives, so
    the two sets are never pooled and the operating point is not fitted to the
    thing being measured.

    A score is flagged when it is >= the threshold. Candidate thresholds are the
    observed benign scores plus one above the maximum, so the chosen point is
    attainable rather than interpolated.
    """
    if not benign_scores:
        return math.nan, math.nan
    candidates = sorted({*benign_scores, max(benign_scores) + 1.0})
    for threshold in candidates:
        false_positives = sum(1 for s in benign_scores if s >= threshold)
        if false_positives / len(benign_scores) <= target_fpr:
            recall = (
                sum(1 for s in positive_scores if s >= threshold) / len(positive_scores)
                if positive_scores
                else math.nan
            )
            return float(threshold), recall
    return math.nan, math.nan
