"""Statistics for v2. Pure functions, tested against published reference values.

Spec §10 fixes the method for each situation, and §11 requires each to reproduce
a published number rather than merely to run. The modules divide the way §3 does:

- `intervals` — single proportions and independent differences
- `paired`    — the same trajectory scored twice: Newcombe's paired method 10
                and exact McNemar
- `bootstrap` — cluster resampling over behaviours, and agreement
- `multiplicity` — Holm over the confirmatory family

Nothing here does I/O, and nothing here knows what a monitor is. That is what
makes the confirmatory analysis runnable on synthetic data with planted ground
truth before any real call is made (§4 task 5).
"""

from channels_v2.stats.intervals import (
    Interval,
    independent_difference,
    wilson,
)
from channels_v2.stats.paired import (
    PairedTable,
    exact_mcnemar,
    paired_difference,
)

__all__ = [
    "Interval",
    "PairedTable",
    "exact_mcnemar",
    "independent_difference",
    "paired_difference",
    "wilson",
]
