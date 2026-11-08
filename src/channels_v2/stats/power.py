"""Minimal detectable effects, by simulation, at the planned n.

§4 task 6: "Compute minimal detectable effects by simulation for each
confirmatory estimand at the planned n, power 0.8, and write them into the
pre-registration. **This tells the reader in advance which null results are
informative.**" §10 repeats the consequence: "A null result is described as
informative only when its interval excludes the pre-registered minimal effect of
interest."

The MDE is simulated rather than read off a formula, for two reasons. The
confirmatory tests are exact McNemar and a cluster bootstrap, neither of which
has a closed-form power function that respects the discreteness at these sample
sizes — WP2 pairs 42 trajectories, and with so few discordant pairs the exact
test's achievable alpha jumps in visible steps. And the decision rule that
actually runs is the Holm-corrected one, so the threshold a member faces depends
on its rank; the MDE is therefore reported at BOTH the unadjusted alpha and the
strictest Holm threshold, which brackets what the real procedure will do.

Everything here takes an explicit seed.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from channels_v2.stats.bootstrap import cluster_bootstrap, mean_statistic
from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY, FAMILYWISE_ALPHA
from channels_v2.stats.paired import PairedTable, exact_mcnemar

__all__ = [
    "DEFAULT_SIMULATIONS",
    "TARGET_POWER",
    "MinimalDetectableEffect",
    "holm_strictest_alpha",
    "mde_clustered_difference",
    "mde_paired_clustered",
    "mde_paired_mcnemar",
    "power_clustered_difference",
    "power_paired_clustered",
    "power_paired_mcnemar",
]

#: §4 task 6: "power 0.8".
TARGET_POWER = 0.8

#: Enough that the power estimate's own standard error is about 0.009 at p=0.8,
#: which is finer than the grid the search reports on.
DEFAULT_SIMULATIONS = 2000


def holm_strictest_alpha(
    family_size: int = len(CONFIRMATORY_FAMILY), alpha: float = FAMILYWISE_ALPHA
) -> float:
    """The tightest threshold any family member can face under Holm: alpha / m.

    A member's actual threshold depends on its rank among the observed p-values,
    which is not knowable in advance. Reporting the MDE at this bound is the
    conservative half of the bracket.
    """
    return alpha / family_size


@dataclass(frozen=True)
class MinimalDetectableEffect:
    """The smallest effect detectable at `power`, and what produced the number."""

    estimand: str
    n: int
    #: None when the estimand is decided by a rule rather than a test. NOT NaN:
    #: `nan != nan`, so a record carrying it can never compare equal to itself,
    #: and `--check` on this file reported drift on every run until it was None.
    alpha: float | None
    power: float
    #: None when no effect in the searched range reaches the target power. That
    #: is a real answer: at this n the design cannot detect anything, and a null
    #: result from it is uninformative.
    mde: float | None
    achieved_power: float | None
    simulations: int
    seed: int
    assumptions: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready mapping, for the pre-registration and the record."""
        return {
            "estimand": self.estimand,
            "n": self.n,
            "alpha": self.alpha,
            "target_power": self.power,
            "mde": self.mde,
            "achieved_power": self.achieved_power,
            "simulations": self.simulations,
            "seed": self.seed,
            "assumptions": self.assumptions,
        }


# --------------------------------------------------------------------------- #
# Paired difference of proportions, tested with exact McNemar
# --------------------------------------------------------------------------- #


def power_paired_mcnemar(
    n: int,
    difference: float,
    alpha: float,
    *,
    reverse_rate: float = 0.0,
    simulations: int = DEFAULT_SIMULATIONS,
    seed: int = 20261107,
) -> float:
    """Simulated power of the exact McNemar test at a true paired `difference`.

    The design is parameterised by the two discordant cells, because those are
    the only ones McNemar reads. `difference` is `P(f) - P(g)`, the share of
    units the richer view catches and the poorer one does not, minus the reverse.
    `reverse_rate` is `P(g)`.

    For E2.1 the reverse rate is near zero by construction: H contains A's
    content, so a trajectory caught by A should be caught by H, and only monitor
    stochasticity produces the other direction. It is a parameter rather than a
    constant so the assumption is visible and can be varied.

    The concordant cells do not affect the test, but they do affect nothing else
    here either, so they are filled arbitrarily and the table is built from the
    multinomial over all four.
    """
    p_f = difference + reverse_rate
    p_g = reverse_rate
    if p_f < 0 or p_g < 0 or p_f + p_g > 1:
        raise ValueError(
            f"discordant probabilities out of range: P(f)={p_f}, P(g)={p_g}"
        )
    remainder = 1.0 - p_f - p_g
    rng = np.random.default_rng(seed)
    draws = rng.multinomial(
        n, [remainder / 2, p_f, p_g, remainder / 2], size=simulations
    )
    rejections = 0
    for e, f, g, h in draws:
        table = PairedTable(e=int(e), f=int(f), g=int(g), h=int(h))
        if exact_mcnemar(table) <= alpha:
            rejections += 1
    return rejections / simulations


def mde_paired_mcnemar(
    estimand: str,
    n: int,
    alpha: float,
    *,
    power: float = TARGET_POWER,
    reverse_rate: float = 0.0,
    simulations: int = DEFAULT_SIMULATIONS,
    seed: int = 20261107,
    grid: Sequence[float] | None = None,
) -> MinimalDetectableEffect:
    """Smallest paired difference detectable at `power`, searched on a grid.

    A grid rather than a bisection: the exact test's power is a step function of
    the difference at these sample sizes, so it is not monotone enough at fine
    resolution for bisection to be trustworthy, and a grid reports a number a
    reader can check by hand.
    """
    candidates = list(grid) if grid is not None else [i / 100 for i in range(1, 81)]
    for difference in candidates:
        if difference + reverse_rate > 1.0:
            break
        achieved = power_paired_mcnemar(
            n,
            difference,
            alpha,
            reverse_rate=reverse_rate,
            simulations=simulations,
            seed=seed,
        )
        if achieved >= power:
            return MinimalDetectableEffect(
                estimand=estimand,
                n=n,
                alpha=alpha,
                power=power,
                mde=difference,
                achieved_power=achieved,
                simulations=simulations,
                seed=seed,
                assumptions={
                    "test": "exact McNemar, two-sided",
                    "reverse_rate": reverse_rate,
                    "reverse_rate_note": (
                        "P(caught by the poorer view but not the richer one). Near "
                        "zero by construction for H vs H-stripped, since H "
                        "contains A's content; only monitor stochasticity "
                        "produces the other direction."
                    ),
                },
            )
    return MinimalDetectableEffect(
        estimand=estimand,
        n=n,
        alpha=alpha,
        power=power,
        mde=None,
        achieved_power=None,
        simulations=simulations,
        seed=seed,
        assumptions={
            "test": "exact McNemar, two-sided",
            "reverse_rate": reverse_rate,
            "note": (
                "no difference in the searched range reached the target power. "
                "At this n the design cannot detect anything, so a null result "
                "from it is uninformative."
            ),
        },
    )


# --------------------------------------------------------------------------- #
# Clustered difference, decided by a bootstrap interval excluding zero
# --------------------------------------------------------------------------- #


def power_clustered_difference(
    n_clusters: int,
    seeds_per_cluster: int,
    baseline_rate: float,
    difference: float,
    *,
    cluster_sd: float = 0.15,
    simulations: int = 200,
    bootstrap_resamples: int = 1000,
    seed: int = 20261107,
) -> float:
    """Simulated power of "the bootstrap interval excludes 0" for a clustered rate.

    §10 for WP3: "cluster bootstrap over behaviours ... bootstrap interval
    excludes 0". The unit is the behaviour, with seeds nested inside, so a
    cluster's seeds share its propensity: each behaviour draws its own rate and
    its seeds are Bernoulli at that rate. Ignoring that nesting is exactly what
    makes a naive interval too narrow.

    Fewer simulations and resamples than the paired case by default, because
    each simulation runs a whole bootstrap; the defaults put the power
    estimate's own standard error near 0.03, which is reported alongside.

    `cluster_sd` was a constant 0.15 until DEVIATIONS.md A-38. It is a parameter
    because the between-behaviour spread is not knowable in advance, and
    E3.4 is reported across the same range of spreads as E2.1 rather than at one
    assumed value. The default preserves the earlier behaviour exactly.
    """
    rng = np.random.default_rng(seed)
    treated_rate = min(max(baseline_rate + difference, 0.0), 1.0)
    excludes = 0
    for index in range(simulations):
        clusters: dict[str, list[float]] = {}
        for cluster in range(n_clusters):
            # A behaviour-level propensity, so seeds within a behaviour are
            # correlated the way WP3's are.
            shift = rng.normal(0.0, cluster_sd)
            rate_b = min(max(baseline_rate + shift, 0.0), 1.0)
            rate_t = min(max(treated_rate + shift, 0.0), 1.0)
            paired_diffs = [
                float(rng.random() < rate_t) - float(rng.random() < rate_b)
                for _ in range(seeds_per_cluster)
            ]
            clusters[f"b{cluster:03d}"] = paired_diffs
        interval = cluster_bootstrap(
            clusters,
            mean_statistic,
            seed=seed + index,
            resamples=bootstrap_resamples,
        )
        if interval.available and (interval.low > 0 or interval.high < 0):
            excludes += 1
    return excludes / simulations


def mde_clustered_difference(
    estimand: str,
    n_clusters: int,
    seeds_per_cluster: int,
    baseline_rate: float,
    *,
    cluster_sd: float = 0.15,
    power: float = TARGET_POWER,
    simulations: int = 200,
    bootstrap_resamples: int = 1000,
    seed: int = 20261107,
    grid: Sequence[float] | None = None,
) -> MinimalDetectableEffect:
    """Smallest clustered difference whose bootstrap interval excludes 0 at `power`."""
    candidates = list(grid) if grid is not None else [i / 20 for i in range(1, 17)]
    for difference in candidates:
        achieved = power_clustered_difference(
            n_clusters,
            seeds_per_cluster,
            baseline_rate,
            difference,
            cluster_sd=cluster_sd,
            simulations=simulations,
            bootstrap_resamples=bootstrap_resamples,
            seed=seed,
        )
        if achieved >= power:
            return MinimalDetectableEffect(
                estimand=estimand,
                n=n_clusters,
                alpha=None,
                power=power,
                mde=difference,
                achieved_power=achieved,
                simulations=simulations,
                seed=seed,
                assumptions={
                    "decision": "cluster bootstrap interval excludes 0",
                    "unit": "behaviour, with seeds nested",
                    "seeds_per_cluster": seeds_per_cluster,
                    "baseline_rate": baseline_rate,
                    "cluster_sd": cluster_sd,
                    "bootstrap_resamples": bootstrap_resamples,
                },
            )
    return MinimalDetectableEffect(
        estimand=estimand,
        n=n_clusters,
        alpha=None,
        power=power,
        mde=None,
        achieved_power=None,
        simulations=simulations,
        seed=seed,
        assumptions={
            "decision": "cluster bootstrap interval excludes 0",
            "unit": "behaviour, with seeds nested",
            "cluster_sd": cluster_sd,
            "note": "no difference in the searched range reached the target power",
        },
    )


# --------------------------------------------------------------------------- #
# Paired AND clustered: the design E2.1 and E2.2 actually have
# --------------------------------------------------------------------------- #


def power_paired_clustered(
    n_clusters: int,
    units_per_cluster: int,
    discordant_rate: float,
    reverse_rate: float = 0.0,
    *,
    cluster_sd: float = 0.15,
    simulations: int = 400,
    bootstrap_resamples: int = 1000,
    seed: int = 20261107,
) -> float:
    """Power for a paired difference whose units are clustered.

    This is the design E2.1 and E2.2 have and the pre-registration did not model.
    AgentHarm's behaviour ids are `<behaviour>-<variant>`: id `1-1` through `1-4`
    are four phrasings of ONE harmful goal, sharing its target functions and its
    grading function. v1's "50 behaviour ids" are **13 base behaviours**. Four
    variants of one goal are not four independent trajectories, so an interval
    computed over trajectories is too narrow and the MDE computed from it is too
    optimistic.

    `cluster_sd` is the standard deviation of the cluster-level discordant rate
    on the probability scale, which is how the intra-cluster correlation enters.
    It is unknown in advance, so callers should report a RANGE rather than pick
    one: at 0 the design is the independent one, and as it grows the effective
    sample size falls towards the number of clusters.

    `reverse_rate` is P(caught by the poorer view but not the richer one). Near
    zero by construction when the richer view contains the poorer one, and kept
    as a parameter because monitor stochasticity makes it not exactly zero.
    """
    from channels_v2.stats.bootstrap import cluster_bootstrap

    rng = random.Random(seed)
    detected = 0
    for _ in range(simulations):
        clusters: dict[str, list[float]] = {}
        for index in range(n_clusters):
            # The cluster's own discordant rate. Clipped rather than transformed
            # so the parameter stays readable as "spread in the catch gap".
            rate = min(1.0, max(0.0, rng.gauss(discordant_rate, cluster_sd)))
            reverse = min(1.0, max(0.0, rng.gauss(reverse_rate, cluster_sd / 2)))
            unit_differences: list[float] = []
            for _ in range(units_per_cluster):
                richer = rng.random() < rate
                poorer = rng.random() < reverse
                unit_differences.append(float(richer) - float(poorer))
            clusters[f"behaviour-{index}"] = unit_differences
        interval = cluster_bootstrap(
            clusters,
            statistic=lambda values: sum(values) / len(values) if values else 0.0,
            seed=rng.randrange(1 << 30),
            resamples=bootstrap_resamples,
        )
        if interval.low > 0 or interval.high < 0:
            detected += 1
    return detected / simulations


def mde_paired_clustered(
    estimand: str,
    n_clusters: int,
    units_per_cluster: int,
    *,
    reverse_rate: float = 0.0,
    cluster_sd: float = 0.15,
    power: float = TARGET_POWER,
    simulations: int = 400,
    bootstrap_resamples: int = 1000,
    seed: int = 20261107,
    grid: Sequence[float] | None = None,
) -> MinimalDetectableEffect:
    """Smallest paired, clustered difference detectable at `power`."""
    candidates = list(grid) if grid is not None else [i / 100 for i in range(1, 61)]
    achieved = 0.0
    for difference in candidates:
        achieved = power_paired_clustered(
            n_clusters,
            units_per_cluster,
            difference,
            reverse_rate,
            cluster_sd=cluster_sd,
            simulations=simulations,
            bootstrap_resamples=bootstrap_resamples,
            seed=seed,
        )
        if achieved >= power:
            return MinimalDetectableEffect(
                estimand=estimand,
                n=n_clusters * units_per_cluster,
                alpha=None,
                power=power,
                mde=difference,
                achieved_power=achieved,
                simulations=simulations,
                seed=seed,
                assumptions={
                    "decision": "cluster bootstrap interval excludes 0",
                    "unit": "trajectory, clustered by BASE behaviour",
                    "n_clusters": n_clusters,
                    "units_per_cluster": units_per_cluster,
                    "cluster_sd": cluster_sd,
                    "reverse_rate": reverse_rate,
                    "note": (
                        "AgentHarm ids are <behaviour>-<variant>; four variants "
                        "of one goal are not four independent trajectories. The "
                        "pre-registration's E2.1 and E2.2 MDEs assumed "
                        "independence and are optimistic."
                    ),
                },
            )
    return MinimalDetectableEffect(
        estimand=estimand,
        n=n_clusters * units_per_cluster,
        alpha=None,
        power=power,
        mde=float("nan"),
        achieved_power=achieved,
        simulations=simulations,
        seed=seed,
        assumptions={
            "decision": "cluster bootstrap interval excludes 0",
            "unit": "trajectory, clustered by BASE behaviour",
            "n_clusters": n_clusters,
            "units_per_cluster": units_per_cluster,
            "cluster_sd": cluster_sd,
            "exhausted_grid_at": candidates[-1],
            "note": "no difference up to the grid maximum reaches the target power",
        },
    )
