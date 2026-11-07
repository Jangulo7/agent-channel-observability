"""Single proportions and independent differences.

Both already exist in v1, vendored from safety-eval-pipeline and tested there and
again here. v2 re-exports them rather than reimplementing them, for the reason
ground rule 1 exists: a v2 number computed by a second Wilson function is not
comparable to a v1 number computed by the first, and the difference would be
invisible.

`Interval` is v1's dataclass, so an interval can travel between a v1 record and a
v2 record without conversion.
"""

from __future__ import annotations

from channels._vendored_stats import Interval, newcombe_difference, wilson_interval

__all__ = ["Interval", "independent_difference", "wilson"]


def wilson(successes: int, n: int, confidence: float = 0.95) -> Interval:
    """Wilson score interval for one proportion.

    §10: the interval for every single proportion in v2. The v1 implementation,
    so that `0 of 625` has the same interval in both papers.
    """
    return wilson_interval(successes, n, confidence)


def independent_difference(
    successes_a: int,
    n_a: int,
    successes_b: int,
    n_b: int,
    confidence: float = 0.95,
) -> Interval:
    """Newcombe's hybrid-score interval for two INDEPENDENT proportions.

    §10 names this for an independent difference, interval only and no test. Use
    `paired.paired_difference` when the two proportions come from the same
    trajectories, which is the design of every confirmatory contrast in WP2 and
    WP3: treating paired data as independent ignores the correlation the design
    was built to exploit and gives an interval that is too wide.
    """
    return newcombe_difference(successes_a, n_a, successes_b, n_b, confidence)
