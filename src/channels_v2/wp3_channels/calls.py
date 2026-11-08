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

__all__ = ["MDE_PATH", "most_conservative_mdes", "registered_call"]

MDE_PATH = REPO_ROOT / "prereg" / "minimal_detectable_effects.json"

#: The design the superseding registration powers its confirmatory family at.
REGISTERED_DESIGN = "all-176-ids-3-seeds"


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
