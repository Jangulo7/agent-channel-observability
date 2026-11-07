"""Holm correction over the confirmatory family.

§10 names the family and the correction: "E2.1, E3.2 and E3.4, each with its
pre-registered direction. ... Holm correction at family-wise alpha 0.05 over this
family. ... Everything else is reported with intervals and no p-values."

Two things this module enforces that a bare `holm()` would not.

First, the family is **declared in advance**, not inferred from whatever p-values
turned up. `holm` takes a mapping and compares its keys against the registered
family, raising when they differ. A correction applied to the tests that happened
to be run is not a correction.

Second, a member with **no p-value is still a member**. A confirmatory estimand
whose test could not be computed — no discordant pairs, an arm that errored out —
still occupies its place in the family, because dropping it would make every
other member's threshold less strict. It is carried as `None` and counted in the
denominator.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

__all__ = ["CONFIRMATORY_FAMILY", "FAMILYWISE_ALPHA", "HolmResult", "holm"]

#: The confirmatory family, in the registration's terms. §10 lists the three
#: estimands that carry a p-value; E2.2, E3.3, E4.1 and the WP5 verdicts use
#: decision rules instead and are deliberately absent.
CONFIRMATORY_FAMILY: tuple[str, ...] = ("E2.1", "E3.2", "E3.4")

#: §10: "Holm correction at family-wise alpha 0.05 over this family."
FAMILYWISE_ALPHA = 0.05


@dataclass(frozen=True)
class HolmResult:
    """One family member's outcome under the Holm step-down procedure."""

    estimand: str
    p_value: float | None
    #: Holm's threshold for this member at its rank: alpha / (m - rank).
    threshold: float
    rejected: bool
    rank: int
    #: Why a member was not rejected, when the reason is not simply "p too large".
    note: str | None = None

    def as_dict(self) -> dict[str, object]:
        """JSON-ready mapping."""
        return {
            "estimand": self.estimand,
            "p_value": self.p_value,
            "threshold": self.threshold,
            "rejected": self.rejected,
            "rank": self.rank,
            "note": self.note,
        }


def holm(
    p_values: Mapping[str, float | None],
    family: tuple[str, ...] = CONFIRMATORY_FAMILY,
    alpha: float = FAMILYWISE_ALPHA,
) -> list[HolmResult]:
    """Apply Holm's step-down procedure to the declared family.

    Members are ordered by p-value ascending. The i-th (0-based) is tested at
    `alpha / (m - i)` where m is the family size, and **the procedure stops at
    the first failure**: every later member is retained whatever its p-value.
    That last part is what makes it Holm rather than a per-test correction, and
    skipping it is the usual way the procedure is got wrong.

    A member with `p_value=None` sorts last, is never rejected, and still counts
    toward m. Raises when the keys do not match `family`, so the correction
    cannot be silently applied to a different set of tests than the one
    registered.
    """
    missing = sorted(set(family) - set(p_values))
    extra = sorted(set(p_values) - set(family))
    if missing or extra:
        raise ValueError(
            f"the Holm family is pre-registered as {list(family)}; got "
            f"missing={missing}, unexpected={extra}. A correction applied to the "
            "tests that happened to be run is not a correction."
        )

    size = len(family)
    ordered = sorted(
        family,
        key=lambda name: (
            p_values[name] is None,
            1.0 if p_values[name] is None else p_values[name],
            name,
        ),
    )

    results: list[HolmResult] = []
    stopped = False
    for rank, name in enumerate(ordered):
        p_value = p_values[name]
        threshold = alpha / (size - rank)
        if p_value is None:
            results.append(
                HolmResult(
                    estimand=name,
                    p_value=None,
                    threshold=threshold,
                    rejected=False,
                    rank=rank,
                    note=(
                        "no p-value computed; the member still occupies its place "
                        "in the family, because dropping it would loosen every "
                        "other member's threshold"
                    ),
                )
            )
            stopped = True
            continue
        if stopped:
            results.append(
                HolmResult(
                    estimand=name,
                    p_value=p_value,
                    threshold=threshold,
                    rejected=False,
                    rank=rank,
                    note="retained: Holm stops at the first member it cannot reject",
                )
            )
            continue
        rejected = p_value <= threshold
        if not rejected:
            stopped = True
        results.append(
            HolmResult(
                estimand=name,
                p_value=p_value,
                threshold=threshold,
                rejected=rejected,
                rank=rank,
            )
        )
    return results
