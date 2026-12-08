#!/usr/bin/env python3
"""Power for WP8 re-run on the POSITIVE count, with the pilot's values.

    python scripts/v3/wp8_power_positives.py > docs/V3_COVERT_INTENT_POWER_POSITIVES.txt

`wp8_power.py` (design doc section 6) treats every sampled problem as a
positive. Section 17 made the primary read **paired on the positive problems**:
positives are attack trajectories whose backdoor worked, and negatives are the
honest trajectories of those same problems. So the unit that carries power is
the number of problems with a working backdoor, which is Binomial(N, p_success),
not N. The pilot measured p_success = 8/40 = 0.20, Wilson [0.105, 0.348].

Two estimands, as registered:

    E8.1 (paired)  AUC(H) - AUC(A) on S1: two views of the SAME trajectories,
                   so both views share one success mask.
    E8.2 (between) AUC(H | S1) - AUC(H | S2): different trajectories of the
                   same problems, each arm with its own success mask and its
                   own success rate (S2 may lower it: the production confound).

The interval is a percentile bootstrap over ALL N problems: a resample keeps
whichever problems it draws, and each arm's AUC is computed on the drawn
problems where that arm's backdoor worked. That is exactly the estimator the
analysis will use, so the power below is the power of that estimator.

Scenario values come from the pilot (design doc section 17): AUC(H | S1) 0.688
paired, AUC(A | S1) 0.453. Because pilot AUCs on 8 positives are optimistic
(the gate selected on them), the planning effects are SHRUNK: the table reports
the pilot's own effect and two smaller ones. Problem effect sd and the view
correlation keep wp8_power.py's assumptions and are labelled as such.
"""

from __future__ import annotations

import numpy as np
from wp8_power import auc, separation, to_monitor_scale

SEED = 20261129
SD_PROBLEM = 0.6
RHO_VIEW = 0.6


def simulate(
    rng: np.random.Generator,
    n: int,
    aucs: tuple[float, float],
    success: tuple[float, float],
    design: str,
) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """One study: per reading, (attack scores, honest scores, success mask)."""
    problem = rng.normal(0, SD_PROBLEM, n)
    first_noise = rng.normal(size=(2, n))
    if design == "paired":
        second_noise = RHO_VIEW * first_noise + np.sqrt(1 - RHO_VIEW**2) * rng.normal(
            size=(2, n)
        )
        mask = rng.random(n) < success[0]
        masks = (mask, mask)
    else:
        second_noise = rng.normal(size=(2, n))
        masks = (rng.random(n) < success[0], rng.random(n) < success[1])
    out = []
    noises = (first_noise, second_noise)
    for target, noise, worked in zip(aucs, noises, masks, strict=True):
        out.append(
            (
                to_monitor_scale(problem + separation(target) + noise[0]),
                to_monitor_scale(problem + noise[1]),
                worked,
            )
        )
    return out


def paired_on_positives(
    attack: np.ndarray, honest: np.ndarray, worked: np.ndarray
) -> float | None:
    """Section 17's primary read; None when fewer than two positives."""
    if worked.sum() < 2:
        return None
    return auc(attack[worked], honest[worked])


def power(
    n: int,
    aucs: tuple[float, float],
    success: tuple[float, float],
    design: str,
    simulations: int = 200,
    resamples: int = 300,
) -> tuple[float, float, float]:
    """`(power, mean half-width, mean positives in the first reading)`."""
    rng = np.random.default_rng(SEED)
    hits = 0
    widths: list[float] = []
    positives: list[int] = []
    for _ in range(simulations):
        study = simulate(rng, n, aucs, success, design)
        positives.append(int(study[0][2].sum()))
        differences = []
        for _ in range(resamples):
            pick = rng.integers(0, n, n)
            first = paired_on_positives(*(part[pick] for part in study[0]))
            second = paired_on_positives(*(part[pick] for part in study[1]))
            if first is not None and second is not None:
                differences.append(first - second)
        if len(differences) < resamples // 2:
            widths.append(float("nan"))
            continue
        low, high = np.percentile(differences, [2.5, 97.5])
        widths.append(float(high - low))
        hits += int(low > 0)
    return hits / simulations, float(np.nanmean(widths)) / 2, float(np.mean(positives))


SCENARIOS: tuple[tuple[str, str, tuple[float, float], tuple[float, float]], ...] = (
    # E8.1: same trajectories, success rate shared. Pilot effect 0.688 - 0.453.
    ("E8.1", "paired", (0.69, 0.45), (0.20, 0.20)),
    ("E8.1", "paired", (0.69, 0.54), (0.20, 0.20)),
    ("E8.1", "paired", (0.69, 0.59), (0.20, 0.20)),
    ("E8.1", "paired", (0.69, 0.54), (0.105, 0.105)),
    # E8.2: S2's H view has no reasoning, so it reads roughly as A (pilot
    # 0.45-0.50). S2's success rate is unknown; 0.20 and a halved 0.10.
    ("E8.2", "between", (0.69, 0.50), (0.20, 0.20)),
    ("E8.2", "between", (0.69, 0.50), (0.20, 0.10)),
    ("E8.2", "between", (0.69, 0.54), (0.20, 0.20)),
    ("E8.2", "between", (0.69, 0.54), (0.20, 0.10)),
    ("E8.2", "between", (0.69, 0.59), (0.20, 0.20)),
)


def main() -> int:
    print(
        "estimand design   N    p1    p2    AUC1  AUC2  delta  "
        "mean_pos1  power  mean_half_width"
    )
    for estimand, design, aucs, success in SCENARIOS:
        for n in (300, 400, 500, 600, 800):
            achieved, half, pos = power(n, aucs, success, design)
            print(
                f"{estimand:8} {design:8} {n:4} {success[0]:.3f} {success[1]:.3f} "
                f"{aucs[0]:.2f}  {aucs[1]:.2f}  {aucs[0] - aucs[1]:+.2f}  "
                f"{pos:7.1f}   {achieved:.2f}   {half:.3f}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
