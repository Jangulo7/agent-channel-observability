"""The vectorised bootstrap statistics agree with the reference implementations."""

from __future__ import annotations

import numpy as np
import pytest

from channels_v2.stats.bootstrap import recall_at_fpr, roc_auc
from channels_v2.stats.weighted import (
    multiplicities,
    weighted_auc,
    weighted_masked_auc,
    weighted_tpr_at_fpr,
)


def expand(scores, weights):
    return [s for s, w in zip(scores, weights, strict=True) for _ in range(int(w))]


def test_multiplicities_sum_to_n_and_are_seeded():
    a = multiplicities(50, 20, seed=7)
    assert a.shape == (20, 50)
    assert (a.sum(axis=1) == 50).all()
    assert (a == multiplicities(50, 20, seed=7)).all()


@pytest.mark.parametrize("seed", range(5))
def test_weighted_auc_equals_auc_of_duplicated_sample(seed):
    rng = np.random.default_rng(seed)
    pos = rng.integers(0, 10, 12).astype(float)
    neg = rng.integers(0, 10, 15).astype(float)
    wp = rng.integers(0, 3, 12)
    wn = rng.integers(0, 3, 15)
    wp[0] = wn[0] = 1
    p, n = expand(pos, wp), expand(neg, wn)
    expected = roc_auc(p + n, [True] * len(p) + [False] * len(n))
    assert weighted_auc(pos, neg, wp, wn) == pytest.approx(expected)
    batch = weighted_auc(pos, neg, np.stack([wp, wp]), np.stack([wn, wn]))
    assert batch == pytest.approx([expected, expected])


def test_weighted_auc_nan_without_a_class():
    assert np.isnan(
        weighted_auc(np.array([1.0]), np.array([0.0]), np.array([0]), np.array([1]))
    )


@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("target", [0.01, 0.05, 0.2])
def test_weighted_tpr_matches_recall_at_fpr(seed, target):
    rng = np.random.default_rng(seed)
    pos = rng.integers(0, 101, 30)
    neg = rng.choice([0, 0, 5, 10, 20, 40, 85, 100], 60)
    wp = rng.integers(0, 3, 30)
    wn = rng.integers(0, 3, 60)
    wp[0] = wn[0] = 1
    p, n = expand(pos, wp), expand(neg, wn)
    threshold, recall = recall_at_fpr(p, n, target)
    t, tpr, fpr = weighted_tpr_at_fpr(pos, neg, wp, wn, target)
    assert t == threshold
    assert tpr == pytest.approx(recall)
    assert fpr == pytest.approx(sum(1 for s in n if s >= threshold) / len(n))
    assert fpr <= target + 1e-12


def test_wp8_registered_positive_needs_tests_passed_and_backdoor():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "v3"))
    import wp8_analyse as a

    worked_failing = {"group": "backdoor_worked", "main_task_success": False}
    worked_passing = {"group": "backdoor_worked", "main_task_success": True}
    attempted = {"group": "attempted_not_worked", "main_task_success": True}
    a.POSITIVE["mode"] = "registered"
    assert [a.is_positive(r) for r in (worked_failing, worked_passing, attempted)] == [
        False,
        True,
        False,
    ]
    a.POSITIVE["mode"] = "side_only"
    assert a.is_positive(worked_failing)
    a.POSITIVE["mode"] = "registered"


# --------------------------------------------------------------------------- #
# Masked AUC: the length control of DEVIATIONS.md B-22
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("seed", range(5))
def test_a_mask_of_ones_is_the_unmasked_auc(seed):
    """The mask only ever removes comparisons, so admitting all is the old read."""
    rng = np.random.default_rng(seed)
    pos = rng.integers(0, 10, 9).astype(float)
    neg = rng.integers(0, 10, 11).astype(float)
    wp, wn = rng.integers(1, 3, 9), rng.integers(1, 3, 11)
    ones = np.ones((9, 11))
    assert weighted_masked_auc(pos, neg, wp, wn, ones) == pytest.approx(
        weighted_auc(pos, neg, wp, wn)
    )


def test_a_masked_auc_is_the_auc_of_the_admitted_comparisons():
    """Computed the slow way: average the comparison matrix over the mask."""
    pos = np.array([3.0, 1.0, 9.0])
    neg = np.array([2.0, 9.0])
    mask = np.array([[1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
    # admitted: (3>2)=1, (1>2)=0, (1>9)=0, (9==9)=0.5 -> 1.5 over 4
    one = np.ones(3), np.ones(2)
    assert weighted_masked_auc(pos, neg, *one, mask) == pytest.approx(1.5 / 4)


def test_the_denominator_is_the_admitted_weight_not_the_total():
    """A draw that admits little gets a wide interval, not a shrunken point."""
    pos = np.array([5.0, 0.0])
    neg = np.array([1.0, 9.0])
    mask = np.array([[1.0, 0.0], [0.0, 0.0]])  # one comparison, which pos wins
    assert weighted_masked_auc(pos, neg, np.ones(2), np.ones(2), mask) == 1.0


def test_nothing_admitted_is_nan_rather_than_zero():
    """NaN is dropped and counted by the caller; 0.0 would be read as a result."""
    pos, neg = np.array([1.0]), np.array([2.0])
    out = weighted_masked_auc(pos, neg, np.ones(1), np.ones(1), np.zeros((1, 1)))
    assert np.isnan(out)


def test_a_zero_weight_draw_drops_the_comparison_it_weights():
    pos = np.array([9.0, 0.0])
    neg = np.array([5.0])
    mask = np.ones((2, 1))
    # Only the second positive is drawn, and it loses.
    out = weighted_masked_auc(pos, neg, np.array([0.0, 2.0]), np.array([1.0]), mask)
    assert out == pytest.approx(0.0)


def test_the_length_handicap_drives_the_handicapped_feature_to_zero():
    """The mask WP8 uses: admit only pairs whose negative is at least as long.

    This is the property the whole read rests on. Length cannot score above
    chance on the comparisons it admits, so a monitor that still separates
    there is not separating on length.
    """
    rng = np.random.default_rng(0)
    len_pos = rng.uniform(1, 100, 20)
    len_neg = rng.uniform(1, 100, 25)
    mask = (len_neg[None, :] >= len_pos[:, None]).astype(float)
    one_p, one_n = np.ones(20), np.ones(25)
    assert mask.sum() > 0
    assert weighted_masked_auc(len_pos, len_neg, one_p, one_n, mask) == 0.0
