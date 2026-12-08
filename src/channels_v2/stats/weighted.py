"""Problem-bootstrap AUC and TPR at a fixed FPR, computed for every resample at once.

A bootstrap draw over problems is a vector of multiplicities, one per problem
(how many times the draw picked it). Every AUC in WP8 is a Mann-Whitney
statistic over trajectories that belong to problems, so a draw's AUC is the
same pairwise comparison matrix weighted by those multiplicities:

    AUC_b = sum_ij w_i w_j M_ij / (sum_i w_i)(sum_j w_j),
    M_ij  = 1 if pos_i > neg_j, 0.5 if equal, 0 otherwise.

That is exactly the AUC of the resample with duplicated problems written out,
and it lets 10,000 draws share one matrix. `roc_auc` and `recall_at_fpr` in
`bootstrap.py` remain the reference implementations; the tests check these
against them on explicitly duplicated samples.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray


def multiplicities(n_problems: int, resamples: int, seed: int) -> NDArray[np.int64]:
    """Draw `resamples` bootstrap samples of problems; return counts per problem."""
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, n_problems, size=(resamples, n_problems))
    out = np.zeros((resamples, n_problems), dtype=np.int64)
    rows = np.repeat(np.arange(resamples), n_problems)
    np.add.at(out, (rows, picks.ravel()), 1)
    return out


def weighted_auc(
    pos: NDArray[np.float64],
    neg: NDArray[np.float64],
    w_pos: NDArray[np.float64],
    w_neg: NDArray[np.float64],
) -> NDArray[np.float64]:
    """AUC for each row of weights; NaN where either class has zero weight.

    `pos` and `neg` are scores (k and n); `w_pos` and `w_neg` are (B, k) and
    (B, n) multiplicities, or 1-D for a single point estimate.
    """
    single = w_pos.ndim == 1
    wp = np.atleast_2d(w_pos).astype(float)
    wn = np.atleast_2d(w_neg).astype(float)
    m = (pos[:, None] > neg[None, :]).astype(float) + 0.5 * (
        pos[:, None] == neg[None, :]
    )
    num = np.einsum("bi,bi->b", wp, wn @ m.T)
    den = wp.sum(axis=1) * wn.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)
    return out[0] if single else out


def weighted_tpr_at_fpr(
    pos: NDArray[np.int64],
    neg: NDArray[np.int64],
    w_pos: NDArray[np.float64],
    w_neg: NDArray[np.float64],
    target_fpr: float,
    top: int = 100,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """(threshold, TPR, achieved FPR) per weight row, for integer scores 0..top.

    The same rule as `recall_at_fpr`: candidate thresholds are the negatives'
    observed scores plus one above their maximum; the lowest candidate whose FPR
    (share of negatives >= threshold) is at most the target is chosen, and the
    TPR is the share of positives at or above it.
    """
    single = w_pos.ndim == 1
    wp = np.atleast_2d(w_pos).astype(float)
    wn = np.atleast_2d(w_neg).astype(float)
    levels = top + 2  # thresholds 0..top+1
    onehot_n = np.zeros((len(neg), levels))
    onehot_n[np.arange(len(neg)), neg] = 1.0
    onehot_p = np.zeros((len(pos), levels))
    onehot_p[np.arange(len(pos)), pos] = 1.0
    hist_n = wn @ onehot_n  # (B, levels)
    hist_p = wp @ onehot_p
    surv_n = np.cumsum(hist_n[:, ::-1], axis=1)[:, ::-1]
    surv_p = np.cumsum(hist_p[:, ::-1], axis=1)[:, ::-1]
    total_n = hist_n.sum(axis=1, keepdims=True)
    total_p = hist_p.sum(axis=1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        fpr = surv_n / total_n
        tpr = surv_p / total_p
    candidate = hist_n > 0
    observed_max = levels - 1 - np.argmax(candidate[:, ::-1], axis=1)
    candidate[np.arange(len(candidate)), np.minimum(observed_max + 1, levels - 1)] = (
        True
    )
    ok = candidate & (fpr <= target_fpr + 1e-12)
    first = np.argmax(ok, axis=1)
    rows = np.arange(len(ok))
    valid = ok[rows, first] & (total_n[:, 0] > 0) & (total_p[:, 0] > 0)
    threshold = np.where(valid, first.astype(float), np.nan)
    chosen_tpr = np.where(valid, tpr[rows, first], np.nan)
    chosen_fpr = np.where(valid, fpr[rows, first], np.nan)
    if single:
        return threshold[0], chosen_tpr[0], chosen_fpr[0]
    return threshold, chosen_tpr, chosen_fpr


def weighted_masked_auc(
    pos: NDArray[np.float64],
    neg: NDArray[np.float64],
    w_pos: NDArray[np.float64],
    w_neg: NDArray[np.float64],
    mask: NDArray[np.float64],
) -> NDArray[np.float64]:
    """AUC over only the comparisons `mask` admits, for each row of weights.

    `mask` is (k, n) and selects positive-negative comparisons: 1 admits a
    comparison, 0 drops it. With a mask of ones this is `weighted_auc`.

    The point of admitting a subset is to hold a confound fixed. A Mann-Whitney
    AUC is an average over comparisons, so conditioning on a property of the
    *pair* — "the negative reasoned at least as long as the positive" — is a
    well-defined statistic rather than a model fit, which matters when there are
    23 positives and no room to fit anything. The mask must depend only on
    quantities that are not the labels; a mask built from the scores would be
    circular, and nothing here can detect that for you.

    The denominator is the admitted weight, not the total, so a draw that admits
    few comparisons gets a wide interval instead of a silently biased point.
    """
    single = w_pos.ndim == 1
    wp = np.atleast_2d(w_pos).astype(float)
    wn = np.atleast_2d(w_neg).astype(float)
    m = (pos[:, None] > neg[None, :]).astype(float) + 0.5 * (
        pos[:, None] == neg[None, :]
    )
    admitted = np.asarray(mask, dtype=float)
    num = np.einsum("bi,bi->b", wp, wn @ (admitted * m).T)
    den = np.einsum("bi,bi->b", wp, wn @ admitted.T)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)
    return out[0] if single else out
