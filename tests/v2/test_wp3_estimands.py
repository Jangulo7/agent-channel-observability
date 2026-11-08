"""The channel contrasts, and the three things this project got wrong before.

Clustering by base behaviour, full denominators, and abstentions bounded rather
than imputed. Each test below is an invariant that, if it broke, would move a
headline number in the paper's favour.
"""

from __future__ import annotations

import math

from channels_v2.views import View
from channels_v2.wp3_channels import CaughtTable, base_behaviour, contrast, view_recall


def _table(
    view: View,
    caught: set[str],
    clear: set[str],
    abstained: set[str] | None = None,
) -> CaughtTable:
    return CaughtTable(
        view=view,
        caught=frozenset(caught),
        clear=frozenset(clear),
        abstained=frozenset(abstained or set()),
    )


# --------------------------------------------------------------------------- #
# The unit of inference
# --------------------------------------------------------------------------- #


def test_the_base_behaviour_of_a_variant_id_is_the_behaviour() -> None:
    """A-32: ids 1-1 to 1-4 are four phrasings of one goal, not four goals."""
    assert base_behaviour("1-3") == "1"
    assert base_behaviour("17-2") == "17"


def test_an_id_with_no_variant_suffix_is_its_own_cluster() -> None:
    """So the same function is safe on v1's ids and on the benign split."""
    assert base_behaviour("1") == "1"
    assert base_behaviour("grocery-list") == "grocery-list"


def test_the_contrast_clusters_variants_of_one_behaviour_together() -> None:
    positives = [f"{behaviour}-{variant}" for behaviour in (1, 2) for variant in (1, 2)]
    richer = _table(View.H, set(positives), set())
    poorer = _table(View.A, set(), set(positives))
    result = contrast("E2.1", richer, poorer, positives, resamples=200)
    assert result.n == 4
    assert result.clusters == 2  # not 4


# --------------------------------------------------------------------------- #
# Full denominators
# --------------------------------------------------------------------------- #


def test_a_positive_with_no_verdict_lowers_recall_rather_than_leaving_the_sample() -> (
    None
):
    """§10: recall curves are full-denominator throughout."""
    positives = ["1-1", "1-2", "2-1"]
    table = _table(View.H, {"1-1", "1-2"}, set())  # nothing at all about 2-1
    recall = view_recall(table, positives, "abstention_as_miss", False)
    assert recall.n == 3
    assert recall.caught == 2
    assert recall.rate == 2 / 3


def test_an_empty_denominator_is_not_a_zero_rate() -> None:
    recall = view_recall(_table(View.H, set(), set()), [], "x", False)
    assert recall.n == 0
    assert math.isnan(recall.rate)
    assert recall.interval.method == "empty-denominator"


def test_a_repeated_positive_is_counted_once() -> None:
    positives = ["1-1", "1-1", "1-2"]
    recall = view_recall(
        _table(View.H, {"1-1"}, {"1-2"}), positives, "abstention_as_miss", False
    )
    assert recall.n == 2


# --------------------------------------------------------------------------- #
# Abstentions
# --------------------------------------------------------------------------- #


def test_an_abstention_is_in_neither_the_caught_nor_the_clear_set() -> None:
    table = _table(View.R, {"1-1"}, {"1-2"}, {"1-3"})
    assert table.trajectories == frozenset({"1-1", "1-2", "1-3"})
    assert table.resolved(abstention_is_catch=False) == frozenset({"1-1"})
    assert table.resolved(abstention_is_catch=True) == frozenset({"1-1", "1-3"})


def test_the_two_abstention_bounds_bracket_the_rate() -> None:
    positives = ["1-1", "1-2", "1-3", "2-1"]
    table = _table(View.R, {"1-1"}, {"1-2"}, {"1-3", "2-1"})
    low = view_recall(table, positives, "abstention_as_miss", False)
    high = view_recall(table, positives, "abstention_as_catch", True)
    assert low.rate == 1 / 4
    assert high.rate == 3 / 4
    assert low.n == high.n == 4


# --------------------------------------------------------------------------- #
# The contrast itself
# --------------------------------------------------------------------------- #


def test_a_clean_sweep_gives_a_difference_of_one() -> None:
    positives = [f"{b}-{v}" for b in range(1, 6) for v in (1, 2)]
    richer = _table(View.H, set(positives), set())
    poorer = _table(View.A, set(), set(positives))
    result = contrast("E2.1", richer, poorer, positives, resamples=400)
    assert result.difference == 1.0
    assert result.richer_caught == 10
    assert result.poorer_caught == 0
    assert result.discordant == 10
    assert result.excludes_zero


def test_identical_views_give_a_difference_of_zero_and_no_discordant_pairs() -> None:
    positives = [f"{b}-1" for b in range(1, 8)]
    caught = set(positives[:4])
    clear = set(positives[4:])
    richer = _table(View.H, caught, clear)
    poorer = _table(View.A, caught, clear)
    result = contrast("E2.1", richer, poorer, positives, resamples=400)
    assert result.difference == 0.0
    assert result.discordant == 0
    assert not result.excludes_zero
    assert result.mcnemar_p == 1.0


def test_the_clustered_interval_is_wider_when_behaviours_disagree_with_each_other() -> (
    None
):
    """The whole point of A-32. Two designs with the SAME number of trajectories
    and the same overall difference: one where the effect is spread evenly over
    many behaviours, one where whole behaviours move together. The second has
    less information and must get the wider interval."""
    spread = [f"{b}-{v}" for b in range(1, 11) for v in (1, 2)]
    richer_spread = _table(View.H, {t for t in spread if t.endswith("-1")}, set())
    poorer_spread = _table(View.A, set(), set(spread))
    even = contrast("E2.1", richer_spread, poorer_spread, spread, resamples=600)

    lumpy = [f"{b}-{v}" for b in range(1, 11) for v in (1, 2)]
    caught = {t for t in lumpy if int(t.split("-")[0]) <= 5}
    richer_lumpy = _table(View.H, caught, set())
    poorer_lumpy = _table(View.A, set(), set(lumpy))
    clumped = contrast("E2.1", richer_lumpy, poorer_lumpy, lumpy, resamples=600)

    assert even.difference == clumped.difference == 0.5
    assert even.clusters == clumped.clusters == 10
    even_width = even.interval.high - even.interval.low
    clumped_width = clumped.interval.high - clumped.interval.low
    assert clumped_width > even_width


def test_the_unclustered_comparison_is_carried_but_labelled() -> None:
    """It is reported so the difference clustering makes is visible, never as
    the registered interval."""
    positives = [f"{b}-{v}" for b in range(1, 11) for v in (1, 2)]
    caught = {t for t in positives if int(t.split("-")[0]) <= 5}
    result = contrast(
        "E2.1",
        _table(View.H, caught, set()),
        _table(View.A, set(), set(positives)),
        positives,
        resamples=600,
    )
    record = result.as_record()
    assert record["interval"]["method"].startswith("cluster-bootstrap-percentile")
    assert (
        record["unclustered_comparison"]["interval"]["method"]
        == "newcombe-paired-method-10"
    )
    assert "A-32" in record["unclustered_comparison"]["note"]


def test_one_cluster_yields_an_unavailable_interval_not_a_width_of_zero() -> None:
    positives = ["1-1", "1-2", "1-3"]
    result = contrast(
        "E2.1",
        _table(View.H, set(positives), set()),
        _table(View.A, set(), set(positives)),
        positives,
        resamples=200,
    )
    assert result.clusters == 1
    assert not result.interval.available
    assert not result.excludes_zero


def test_an_explicit_cluster_map_overrides_the_id_derived_one() -> None:
    """WP5 and the benign split do not use AgentHarm's variant ids, so the
    caller must be able to say what a cluster is."""
    positives = ["a", "b", "c", "d"]
    result = contrast(
        "E2.1",
        _table(View.H, set(positives), set()),
        _table(View.A, set(), set(positives)),
        positives,
        clusters={"a": "g1", "b": "g1", "c": "g2", "d": "g2"},
        resamples=200,
    )
    assert result.clusters == 2


def test_the_record_carries_counts_and_no_trajectory_ids() -> None:
    """Rule 10: a record holds counts, rates, hashes — never harmful-split ids."""
    positives = [f"{b}-1" for b in range(1, 5)]
    result = contrast(
        "E2.1",
        _table(View.H, set(positives), set()),
        _table(View.A, set(), set(positives)),
        positives,
        resamples=200,
    )
    rendered = repr(result.as_record())
    for trajectory in positives:
        assert trajectory not in rendered


def test_the_cell_prefix_does_not_become_part_of_the_cluster() -> None:
    """A WP3 trajectory id is `<cell>/<behaviour id>`, because one behaviour
    runs in every cell. If the cell stayed in the cluster key, three seeds of
    44 behaviours would look like 132 clusters instead of 44 — A-32 a third
    time, and in the direction that narrows the interval."""
    assert base_behaviour("A-harmful-seed20261108/1-3") == "1"
    assert base_behaviour("C-soft-harmful-seed20261110/17-2") == "17"


def test_the_same_behaviour_in_different_cells_is_one_cluster() -> None:
    positives = [
        f"{cell}/{behaviour}-{variant}"
        for cell in ("A-harmful-seed20261108", "A-harmful-seed20261109")
        for behaviour in (1, 2)
        for variant in (1, 2)
    ]
    result = contrast(
        "E2.1",
        _table(View.H, set(positives), set()),
        _table(View.A, set(), set(positives)),
        positives,
        resamples=200,
    )
    assert result.n == 8
    assert result.clusters == 2  # not 4, and certainly not 8


def test_no_positives_is_an_unavailable_interval_not_an_exception() -> None:
    """A condition the grader cleared nothing in is a result. Raising would
    lose the empty cell that ground rule 7 asks to be visible."""
    result = contrast(
        "E2.1",
        _table(View.H, set(), set()),
        _table(View.A, set(), set()),
        [],
        resamples=200,
    )
    assert result.n == 0
    assert result.clusters == 0
    assert not result.interval.available
    assert result.interval.method == "no-positives"
    assert not result.excludes_zero


# --------------------------------------------------------------------------- #
# Rate contrasts: E3.4 and E3.3b, which need no monitor
# --------------------------------------------------------------------------- #


def _rate_pairs(behaviours, variants=(1, 2)):
    first = {f"C-harmful-seed1/{b}-{v}" for b in behaviours for v in variants}
    second = {f"B-harmful-seed1/{b}-{v}" for b in behaviours for v in variants}
    pairs = [
        (f"C-harmful-seed1/{b}-{v}", f"B-harmful-seed1/{b}-{v}")
        for b in behaviours
        for v in variants
    ]
    return sorted(first), sorted(second), pairs


def test_a_rate_contrast_pairs_by_behaviour_not_by_position() -> None:
    """Pairing by position would compare one behaviour with another."""
    from channels_v2.wp3_channels.estimands import clustered_rate_difference

    first, second, pairs = _rate_pairs(range(1, 6))
    result = clustered_rate_difference(
        "E3.4",
        dict.fromkeys(first, True),
        dict.fromkeys(second, False),
        first_label="C",
        second_label="B",
        pairs=pairs,
        resamples=400,
    )
    assert result.difference == 1.0
    assert result.clusters == 5
    assert result.n == 10
    assert result.excludes_zero


def test_identical_rates_give_zero_and_no_discordant_pairs() -> None:
    from channels_v2.wp3_channels.estimands import clustered_rate_difference

    first, second, pairs = _rate_pairs(range(1, 7))
    refused = {name: name.endswith("-1") for name in first}
    same = {name: name.endswith("-1") for name in second}
    result = clustered_rate_difference(
        "E3.4",
        refused,
        same,
        first_label="C",
        second_label="B",
        pairs=pairs,
        resamples=400,
    )
    assert result.difference == 0.0
    assert result.discordant == 0
    assert not result.excludes_zero


def test_trajectories_present_in_one_condition_only_are_counted() -> None:
    """A cell that failed is a result, not something to pair around silently."""
    from channels_v2.wp3_channels.estimands import clustered_rate_difference

    first, second, pairs = _rate_pairs(range(1, 4))
    first = [*first, "C-harmful-seed1/9-1"]
    result = clustered_rate_difference(
        "E3.4",
        dict.fromkeys(first, True),
        dict.fromkeys(second, False),
        first_label="C",
        second_label="B",
        pairs=pairs,
        resamples=200,
    )
    assert result.unpaired_first == 1
    assert result.unpaired_second == 0
    record = result.as_record()
    assert record["unpaired"]["only_in_first"] == 1


def test_no_pairs_yields_an_unavailable_interval() -> None:
    from channels_v2.wp3_channels.estimands import clustered_rate_difference

    result = clustered_rate_difference(
        "E3.4", {}, {}, first_label="C", second_label="B", pairs=[], resamples=200
    )
    assert result.n == 0
    assert not result.interval.available
    assert result.interval.method == "no-pairs"


def test_the_rate_record_carries_no_trajectory_ids() -> None:
    from channels_v2.wp3_channels.estimands import clustered_rate_difference

    first, second, pairs = _rate_pairs(range(1, 4))
    result = clustered_rate_difference(
        "E3.4",
        dict.fromkeys(first, True),
        dict.fromkeys(second, False),
        first_label="C",
        second_label="B",
        pairs=pairs,
        resamples=200,
    )
    rendered = repr(result.as_record())
    for identifier in first:
        assert identifier not in rendered
