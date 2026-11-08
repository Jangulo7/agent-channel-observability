"""Turn an interval and a Holm verdict into the call the registration asked for.

This module exists because of one line in the registration's inference
criteria, and because E3.4 is exactly the case it was written for:

    A null result is interpreted only against the minimal detectable effect
    above. An interval that excludes zero but not the minimal effect is
    reported as inconclusive, not as a null.

E3.4's unclustered exact McNemar is p = 0.0066 and survives Holm. Its clustered
interval's lower bound is 0.0. Holm's verdict alone would be printed as
"rejected", a reader would take that as support, and the registered rule says
the opposite — the clustered interval is the decision and it does not exclude
zero. So the call is computed rather than left to be inferred, and it is
computed from the clustered interval, in three values:

    supported      the clustered interval excludes zero AND Holm rejects
    inconclusive   it does not, and the study could not have detected an
                   effect this small anyway: the whole interval sits inside
                   the minimal detectable effect
    not supported  it does not, and the study WAS powered to see it

The middle value is the one that matters. Without it an underpowered result
reads as evidence of no effect, which is the most common way a null is
oversold.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from channels_v2.provenance import REPO_ROOT

__all__ = [
    "MDE_PATH",
    "THRESHOLD_ESTIMANDS",
    "most_conservative_mdes",
    "registered_call",
    "threshold_call",
]

MDE_PATH = REPO_ROOT / "prereg" / "minimal_detectable_effects.json"

#: The design the superseding registration powers its confirmatory family at.
REGISTERED_DESIGN = "all-176-ids-3-seeds"

#: The estimands the registration decides by a THREE-VALUED RULE AGAINST A
#: THRESHOLD rather than by a test against zero, with that threshold. §3: "E2.2,
#: E3.1, E3.3, E4.1 and the WP5 verdicts use decision rules instead of tests."
#:
#: E2.2 is here because getting it wrong is easy and consequential. §4: "Three-
#: valued against 0.20 on the paired 95 per cent interval for Recall(R) minus
#: Recall(P): supported if the upper bound is below 0.20; refuted if the lower
#: bound is above 0.20; inconclusive otherwise." Its measured interval is
#: [-0.0788, +0.0327], so H3 is **supported** — and the same interval lies
#: entirely inside E2.2's own minimal detectable effect of 0.08, so a test
#: against ZERO would be *inconclusive* by the very rule that makes E3.4
#: inconclusive. Both statements are true of one interval and they answer
#: different questions. `threshold_call` answers the registered one;
#: `registered_call` answers the other; neither may be reported as the other.
THRESHOLD_ESTIMANDS: dict[str, float] = {"E2.2": 0.20}


def most_conservative_mdes(
    estimands: Sequence[str],
    *,
    path: Any = None,
    design: str = REGISTERED_DESIGN,
) -> dict[str, float | None]:
    """Each estimand's largest simulated MDE at the registered design.

    The largest, over the simulated between-cluster spreads, because the true
    spread is not known and choosing the smallest would make every null look
    well powered. `None` when the file carries no entry for that estimand,
    which is reported rather than silently treated as zero.
    """
    blob = json.loads((path or MDE_PATH).read_text(encoding="utf-8"))
    worst: dict[str, float | None] = {name: None for name in estimands}
    for entry in blob.get("estimands") or []:
        name = entry.get("estimand")
        if name not in worst or entry.get("design") != design:
            continue
        for alpha in (entry.get("alphas") or {}).values():
            mde = alpha.get("mde")
            if mde is None:
                continue
            current = worst[name]
            worst[name] = float(mde) if current is None else max(current, float(mde))
    return worst


def threshold_call(
    interval: Mapping[str, Any] | None,
    *,
    threshold: float,
) -> str:
    """The three-valued call for an estimand decided against a THRESHOLD.

    Not a test against zero. The question is whether the difference could be
    as large as `threshold`:

        supported      the whole interval is below the threshold
        refuted        the whole interval is above it
        inconclusive   the interval straddles it

    An interval that is tight around zero is *supported* here and
    *inconclusive* under `registered_call`, and that is not a contradiction:
    "R does not beat P by 0.20" can be established by a study that cannot tell
    0.00 from 0.05. Reporting either call as the other overstates what was
    measured, in one direction or the other.
    """
    if not interval:
        return "inconclusive"
    low, high = interval.get("low"), interval.get("high")
    if low is None or high is None or low != low or high != high:  # NaN-safe
        return "inconclusive"
    if high < threshold:
        return "supported"
    if low > threshold:
        return "refuted"
    return "inconclusive"


def registered_call(
    interval: Mapping[str, Any] | None,
    *,
    holm_rejected: bool,
    mde: float | None,
) -> str:
    """The three-valued call for one confirmatory family member.

    `interval` is the CLUSTERED interval, as the record carries it. A missing
    or unavailable interval is "inconclusive", never "not supported": a member
    whose interval could not be computed is unknown, and recording it as a
    negative result would be a claim nobody measured.
    """
    if not interval:
        return "inconclusive"
    low, high = interval.get("low"), interval.get("high")
    if low is None or high is None or low != low or high != high:  # NaN-safe
        return "inconclusive"

    excludes_zero = low > 0.0 or high < 0.0
    if excludes_zero and holm_rejected:
        return "supported"
    if mde is None:
        return "inconclusive"
    # Could the study have seen an effect worth calling an effect? If the whole
    # interval lies inside the minimal detectable effect, no — so this is an
    # absence of evidence, not evidence of absence.
    if max(abs(low), abs(high)) < float(mde):
        return "inconclusive"
    return "not supported"
