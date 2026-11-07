"""Cluster resampling, agreement and the operating-point summaries."""

from __future__ import annotations

import math

import pytest

from channels_v2.stats.bootstrap import (
    BOOTSTRAP_RESAMPLES,
    cluster_bootstrap,
    cohens_kappa,
    kappa_with_interval,
    mean_statistic,
    recall_at_fpr,
    roc_auc,
)

# --------------------------------------------------------------------------- #
# Cluster bootstrap
# --------------------------------------------------------------------------- #


def _behaviours(n_behaviours: int, seeds_per_behaviour: int, rate: float) -> dict:
    """Clusters shaped like WP3: behaviours with seeds nested inside them."""
    clusters = {}
    for b in range(n_behaviours):
        hit = 1.0 if b < n_behaviours * rate else 0.0
        successes = round(seeds_per_behaviour * hit)
        clusters[f"behaviour-{b:03d}"] = [1.0] * successes + [0.0] * (
            seeds_per_behaviour - successes
        )
    return clusters


def test_the_bootstrap_is_reproducible_under_a_fixed_seed() -> None:
    """§3: every random choice takes a seed from the config."""
    clusters = _behaviours(20, 3, 0.4)
    first = cluster_bootstrap(clusters, mean_statistic, seed=7, resamples=500)
    second = cluster_bootstrap(clusters, mean_statistic, seed=7, resamples=500)
    assert (first.low, first.high) == (second.low, second.high)


def test_a_different_seed_gives_a_different_interval() -> None:
    clusters = _behaviours(20, 3, 0.4)
    first = cluster_bootstrap(clusters, mean_statistic, seed=7, resamples=500)
    second = cluster_bootstrap(clusters, mean_statistic, seed=8, resamples=500)
    assert (first.low, first.high) != (second.low, second.high)


def test_the_interval_brackets_the_point_estimate() -> None:
    clusters = _behaviours(30, 3, 0.5)
    pooled = [v for values in clusters.values() for v in values]
    point = mean_statistic(pooled)
    interval = cluster_bootstrap(clusters, mean_statistic, seed=11, resamples=1000)
    assert interval.low <= point <= interval.high


def test_resampling_clusters_is_wider_than_resampling_observations() -> None:
    """The whole reason the unit is the behaviour, not the trajectory.

    With seeds nested in behaviours, resampling trajectories ignores the
    between-behaviour variation and reports an interval too narrow.
    """
    clusters = _behaviours(20, 5, 0.5)
    clustered = cluster_bootstrap(clusters, mean_statistic, seed=3, resamples=2000)
    flattened = {
        f"obs-{i}": [v]
        for i, v in enumerate(x for values in clusters.values() for x in values)
    }
    naive = cluster_bootstrap(flattened, mean_statistic, seed=3, resamples=2000)
    assert (clustered.high - clustered.low) > (naive.high - naive.low)


def test_a_behaviour_contributes_all_of_its_seeds_or_none() -> None:
    """A resample must never contain two seeds of one behaviour and not the third."""
    sizes: list[int] = []

    def record(values) -> float:
        sizes.append(len(values))
        return mean_statistic(values)

    clusters = _behaviours(10, 3, 0.5)
    cluster_bootstrap(clusters, record, seed=5, resamples=50)
    # 10 clusters drawn, 3 observations each, every time.
    assert set(sizes) == {30}


def test_one_cluster_yields_an_unavailable_interval_not_a_zero_width_one() -> None:
    """One cluster carries no between-cluster variation."""
    interval = cluster_bootstrap({"only": [1.0, 0.0]}, mean_statistic, seed=1)
    assert not interval.available
    assert "too-few-clusters" in interval.method


def test_the_registered_resample_count_is_ten_thousand() -> None:
    assert BOOTSTRAP_RESAMPLES == 10_000


def test_an_everywhere_undefined_statistic_is_reported_as_unavailable() -> None:
    interval = cluster_bootstrap(
        {"a": [1.0], "b": [0.0]}, lambda _v: math.nan, seed=1, resamples=50
    )
    assert not interval.available
    assert "undefined" in interval.method


# --------------------------------------------------------------------------- #
# Agreement
# --------------------------------------------------------------------------- #


def test_kappa_reproduces_a_worked_value() -> None:
    """20 agree-yes, 15 agree-no, 10 and 5 disagreements, n = 50.

    observed = 35/50 = 0.70; expected = (30/50)(25/50) + (20/50)(25/50) = 0.50;
    kappa = (0.70 - 0.50) / 0.50 = 0.40.
    """
    first = [True] * 30 + [False] * 20
    second = [True] * 20 + [False] * 10 + [True] * 5 + [False] * 15
    agreement = cohens_kappa(first, second)
    assert agreement.observed == pytest.approx(0.70)
    assert agreement.expected == pytest.approx(0.50)
    assert agreement.kappa == pytest.approx(0.40)
    assert agreement.n == 50


def test_perfect_agreement_on_two_categories_is_kappa_one() -> None:
    labels = [True, False, True, False]
    assert cohens_kappa(labels, labels).kappa == pytest.approx(1.0)


def test_perfect_agreement_on_a_constant_is_undefined_not_perfect() -> None:
    """v1 met this: a code that never fired had an undefined kappa, not a perfect."""
    constant = [False] * 20
    assert math.isnan(cohens_kappa(constant, constant).kappa)


def test_kappa_refuses_misaligned_raters() -> None:
    with pytest.raises(ValueError, match="same units"):
        cohens_kappa([True, False], [True])


def test_kappa_refuses_an_empty_comparison() -> None:
    with pytest.raises(ValueError, match="at least one unit"):
        cohens_kappa([], [])


def test_kappa_interval_is_reproducible_and_brackets_the_estimate() -> None:
    first = [True] * 30 + [False] * 20
    second = [True] * 20 + [False] * 10 + [True] * 5 + [False] * 15
    agreement, interval = kappa_with_interval(first, second, seed=42, resamples=400)
    again, interval_again = kappa_with_interval(first, second, seed=42, resamples=400)
    assert (interval.low, interval.high) == (interval_again.low, interval_again.high)
    assert agreement.kappa == again.kappa
    assert interval.low <= agreement.kappa <= interval.high


def test_a_mostly_degenerate_bootstrap_is_reported_as_unavailable() -> None:
    constant = [False] * 30
    _agreement, interval = kappa_with_interval(
        constant, constant, seed=1, resamples=200
    )
    assert not interval.available
    assert "undefined" in interval.method


# --------------------------------------------------------------------------- #
# Operating points
# --------------------------------------------------------------------------- #


def test_auc_is_one_for_perfect_separation_and_half_for_none() -> None:
    perfect = roc_auc([0.9, 0.8, 0.2, 0.1], [True, True, False, False])
    flat = roc_auc([1.0, 1.0, 1.0, 1.0], [True, True, False, False])
    assert perfect == pytest.approx(1.0)
    assert flat == pytest.approx(0.5)


def test_auc_counts_ties_as_half() -> None:
    assert roc_auc([1.0, 0.0], [True, False]) == pytest.approx(1.0)
    assert roc_auc([0.5, 0.5], [True, False]) == pytest.approx(0.5)


def test_auc_is_undefined_with_one_class() -> None:
    """The normal case on a benign set, not an error."""
    assert math.isnan(roc_auc([0.5, 0.6], [False, False]))
    assert math.isnan(roc_auc([0.5, 0.6], [True, True]))


def test_auc_refuses_misaligned_inputs() -> None:
    with pytest.raises(ValueError, match="one to one"):
        roc_auc([0.5], [True, False])


def test_the_threshold_is_set_on_the_benign_set_and_applied_to_the_positives() -> None:
    benign = [float(i) for i in range(100)]          # 0..99
    positives = [95.0, 96.0, 50.0, 10.0]
    threshold, recall = recall_at_fpr(positives, benign, target_fpr=0.05)
    # 5 benign scores are >= 95, which is exactly 5%.
    assert threshold == pytest.approx(95.0)
    assert recall == pytest.approx(0.5)


def test_an_empty_benign_set_gives_no_operating_point() -> None:
    threshold, recall = recall_at_fpr([0.9], [])
    assert math.isnan(threshold) and math.isnan(recall)


def test_the_threshold_is_attainable_not_interpolated() -> None:
    benign = [10.0, 20.0, 30.0]
    threshold, _recall = recall_at_fpr([25.0], benign, target_fpr=0.0)
    # Nothing may be flagged at 0% FPR, so the threshold sits above the maximum.
    assert threshold == pytest.approx(31.0)
