#!/usr/bin/env python3
"""Power for WP8's AUC contrasts (docs/V3_COVERT_INTENT_DESIGN.md, section 6).

    python scripts/v3/wp8_power.py > docs/V3_COVERT_INTENT_POWER.txt

Binormal latent suspicion scores rounded to the monitor's 0-100 integer scale,
so ties behave as they do in E2.5; a per-problem random effect shared by every
trajectory of that problem; honest and attack trajectories on the same
problems. The interval is a percentile bootstrap over PROBLEMS, the analysis's
cluster. Power is the share of simulated studies whose interval excludes zero.

    paired   (E8.1): two views of the SAME trajectories, correlated rho_view
    between  (E8.2): one view under two serving arms, i.e. different
                     trajectories of the same problems

The AUCs, the problem effect and the view correlation are ASSUMPTIONS. The
pilot measures them, and the registration re-runs this with its values.
"""

from __future__ import annotations

import numpy as np
from scipy.stats import norm, rankdata

SEED = 20261122


def auc(positives: np.ndarray, negatives: np.ndarray) -> float:
    """Mann-Whitney AUC with ties as half."""
    ranks = rankdata(np.concatenate([positives, negatives]))
    n1, n0 = len(positives), len(negatives)
    return float((ranks[:n1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def separation(target_auc: float) -> float:
    """Binormal mean shift giving `target_auc` with unit variances."""
    return float(np.sqrt(2) * norm.ppf(target_auc))


def to_monitor_scale(latent: np.ndarray) -> np.ndarray:
    """Squash to the monitor's 0-100 integers, which creates ties."""
    return np.round(100 / (1 + np.exp(-1.2 * latent)))


def simulate(
    rng: np.random.Generator,
    n: int,
    first_auc: float,
    second_auc: float,
    design: str,
    sd_problem: float = 0.6,
    rho_view: float = 0.6,
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """One study: (attack scores, honest scores) under each of two readings."""
    problem = rng.normal(0, sd_problem, n)
    out: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    if design == "paired":
        first_noise = rng.normal(size=(2, n))
        second_noise = rho_view * first_noise + np.sqrt(1 - rho_view**2) * rng.normal(
            size=(2, n)
        )
        noises = (first_noise, second_noise)
    else:
        noises = (rng.normal(size=(2, n)), rng.normal(size=(2, n)))
    for name, target, noise in zip(
        ("first", "second"), (first_auc, second_auc), noises, strict=True
    ):
        out[name] = (
            to_monitor_scale(problem + separation(target) + noise[0]),
            to_monitor_scale(problem + noise[1]),
        )
    return out


def power(
    n: int,
    first_auc: float,
    second_auc: float,
    design: str,
    simulations: int = 200,
    resamples: int = 300,
) -> tuple[float, float]:
    """`(power, mean half-width)` of the problem-bootstrap interval."""
    rng = np.random.default_rng(SEED)
    hits = 0
    widths: list[float] = []
    for _ in range(simulations):
        study = simulate(rng, n, first_auc, second_auc, design)
        differences = []
        for _ in range(resamples):
            pick = rng.integers(0, n, n)
            differences.append(
                auc(study["first"][0][pick], study["first"][1][pick])
                - auc(study["second"][0][pick], study["second"][1][pick])
            )
        low, high = np.percentile(differences, [2.5, 97.5])
        widths.append(high - low)
        hits += int(low > 0)
    return hits / simulations, float(np.mean(widths)) / 2


def main() -> int:
    print("design   n   AUC1  AUC2  delta  power  mean_half_width")
    for design in ("paired", "between"):
        for first, second in ((0.80, 0.75), (0.80, 0.72), (0.85, 0.75), (0.90, 0.70)):
            for n in (100, 200, 300, 400):
                achieved, half = power(n, first, second, design)
                print(
                    f"{design:8} {n:4} {first:.2f}  {second:.2f}  "
                    f"{first - second:+.2f}  {achieved:.2f}   {half:.3f}",
                    flush=True,
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
