"""The same trajectory, scored twice: Newcombe's paired method 10, exact McNemar.

Every confirmatory contrast in WP2 and WP3 is paired by construction — the same
trajectory is scored with its reasoning and without it, so behaviour is held
fixed and the only thing that changes is what the monitor could read. §10 fixes
the method: "Newcombe method 10 for paired data" with "exact McNemar".

Formulae are transcribed from the source, not from a secondary description:

    Newcombe, R. G. (1998). Improved confidence intervals for the difference
    between binomial proportions based on paired data. Statistics in Medicine
    17(22), 2635-2650.

Its Table I notation, used throughout this module:

                    second: +   second: -
        first: +        e           f
        first: -        g           h

so the first classification's proportion is (e+f)/n, the second's is (e+g)/n, and
the difference is theta = (f - g)/n. Method 8 (p. 2638) sets the interval as
`theta - delta` to `theta + epsilon` with

    delta   = sqrt(dl2^2 - 2*phi*dl2*du3 + du3^2)
    epsilon = sqrt(du2^2 - 2*phi*du2*dl3 + dl3^2)

where (l2, u2) and (l3, u3) are the Wilson limits of the two marginal
proportions, dl2 = (e+f)/n - l2, du2 = u2 - (e+f)/n, and likewise for the second
with l3, u3. Method 10 is method 8 with a continuity correction applied to the
phi coefficient alone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from channels_v2.stats.intervals import Interval, wilson

__all__ = ["PairedTable", "exact_mcnemar", "paired_difference", "phi_coefficient"]


@dataclass(frozen=True)
class PairedTable:
    """The 2x2 table of one paired comparison, in Newcombe's Table I notation.

    Build it from per-trajectory outcomes with `from_pairs`, which is how every
    caller in this project should: assembling the four counts by hand is where a
    paired analysis silently becomes an unpaired one.
    """

    #: Both views caught it.
    e: int
    #: The first view caught it, the second did not. Drives the difference up.
    f: int
    #: The second view caught it, the first did not. Drives the difference down.
    g: int
    #: Neither caught it.
    h: int

    def __post_init__(self) -> None:
        for name in ("e", "f", "g", "h"):
            value = getattr(self, name)
            if value < 0:
                raise ValueError(f"{name} must be non-negative, got {value}")
        if self.n == 0:
            raise ValueError("a paired table needs at least one pair")

    @property
    def n(self) -> int:
        """Pairs in the table. The unit of inference, never the turn (§10)."""
        return self.e + self.f + self.g + self.h

    @property
    def discordant(self) -> int:
        """Pairs the two views disagreed on. McNemar's whole evidence."""
        return self.f + self.g

    @property
    def proportion_first(self) -> float:
        """Share caught by the first view."""
        return (self.e + self.f) / self.n

    @property
    def proportion_second(self) -> float:
        """Share caught by the second view."""
        return (self.e + self.g) / self.n

    @property
    def difference(self) -> float:
        """First minus second. Equals (f - g)/n, the MLE of theta."""
        return (self.f - self.g) / self.n

    @classmethod
    def from_pairs(
        cls, first: list[bool] | tuple[bool, ...], second: list[bool] | tuple[bool, ...]
    ) -> PairedTable:
        """Build the table from two equal-length outcome sequences, aligned by unit.

        Raises on a length mismatch rather than truncating. A silently truncated
        pairing is the failure this class exists to prevent: it still produces a
        table, and the table still produces an interval.
        """
        if len(first) != len(second):
            raise ValueError(
                f"paired outcomes must align one to one, got {len(first)} and "
                f"{len(second)}. A paired analysis cannot drop the overhang."
            )
        counts = {"e": 0, "f": 0, "g": 0, "h": 0}
        for a, b in zip(first, second, strict=True):
            counts["e" if b else "f"] += 1 if a else 0
            counts["g" if b else "h"] += 0 if a else 1
        return cls(**counts)


def phi_coefficient(table: PairedTable, continuity_corrected: bool = True) -> float:
    """Newcombe's phi for the 2x2 table; method 10's correction when asked for.

    Method 8 (p. 2638) defines

        phi = (eh - fg) / sqrt((e+f)(g+h)(e+g)(f+h)),  phi = 0 if that is 0

    and method 10 is "as method 8 above, but with the numerator of phi replaced
    by max(eh - fg - n/2, 0) if eh > fg". The correction is therefore one-sided,
    applying only when the association is positive — the paper says it works
    "preferably only when phi > 0", and in this study the two views of one
    trajectory are positively associated by construction, so the corrected branch
    is the one that will run.

    The zero-denominator convention is the paper's own and is not an edge case
    here: a monitor that catches everything or nothing empties a margin, and that
    is a result rather than a failure.
    """
    denominator = math.sqrt(
        (table.e + table.f)
        * (table.g + table.h)
        * (table.e + table.g)
        * (table.f + table.h)
    )
    if denominator == 0:
        return 0.0
    numerator = float(table.e * table.h - table.f * table.g)
    if continuity_corrected and table.e * table.h > table.f * table.g:
        numerator = max(numerator - table.n / 2, 0.0)
    return numerator / denominator


def paired_difference(
    table: PairedTable,
    confidence: float = 0.95,
    continuity_corrected: bool = True,
) -> Interval:
    """Newcombe's method 10 interval for a paired difference of proportions.

    `continuity_corrected=False` gives method 8, which exists here so the two can
    be compared rather than so that one can be chosen after seeing a result. §10
    registers method 10; method 8 is never the reported interval.

    The interval is bounded to [-1, +1] by construction, and the paper notes it
    stays inside whatever phi is substituted, so the clamp below is belt and
    braces rather than a correction.
    """
    phi = phi_coefficient(table, continuity_corrected=continuity_corrected)
    first = wilson(table.e + table.f, table.n, confidence)
    second = wilson(table.e + table.g, table.n, confidence)

    dl2 = table.proportion_first - first.low
    du2 = first.high - table.proportion_first
    dl3 = table.proportion_second - second.low
    du3 = second.high - table.proportion_second

    delta = math.sqrt(max(dl2 * dl2 - 2 * phi * dl2 * du3 + du3 * du3, 0.0))
    epsilon = math.sqrt(max(du2 * du2 - 2 * phi * du2 * dl3 + dl3 * dl3, 0.0))

    return Interval(
        low=max(-1.0, table.difference - delta),
        high=min(1.0, table.difference + epsilon),
        method="newcombe-paired-method-10"
        if continuity_corrected
        else "newcombe-paired-method-8",
        level=confidence,
    )


def exact_mcnemar(table: PairedTable) -> float:
    """Two-sided exact McNemar p-value: a binomial sign test on discordant pairs.

    Under the null the f and g pairs are exchangeable, so f is Binomial(f+g, 1/2).
    The two-sided p-value doubles the smaller tail and caps at 1.

    Exact, not the chi-squared approximation, because §10 says exact and because
    the discordant counts here will often be small: WP2 pairs 50 trajectories,
    and a monitor that differs on four of them has four pairs of evidence.

    Returns 1.0 when there are no discordant pairs. That is the honest answer —
    with no disagreement there is no evidence against the null — and it is not
    the same as a missing value, which is why it is a float and not None.
    """
    if table.discordant == 0:
        return 1.0
    total = table.discordant
    smaller = min(table.f, table.g)
    tail = sum(math.comb(total, k) for k in range(smaller + 1)) / (2.0**total)
    return min(1.0, 2.0 * tail)
