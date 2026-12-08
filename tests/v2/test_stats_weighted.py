"""The vectorised bootstrap statistics agree with the reference implementations."""

from __future__ import annotations

import numpy as np
import pytest

from channels_v2.stats.bootstrap import recall_at_fpr, roc_auc
from channels_v2.stats.weighted import (
    multiplicities,
    weighted_auc,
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
