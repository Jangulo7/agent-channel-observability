"""The registered contrasts, assembled from caught-tables.

One function per estimand group, so the analysis plan's `function` column and
this module can be read against each other. Nothing here chooses a comparison
after seeing a number: the list of contrasts is fixed at import, and a contrast
whose views are missing is reported as unavailable rather than skipped.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from channels_v2.stats.bootstrap import BOOTSTRAP_RESAMPLES
from channels_v2.views import View
from channels_v2.wp3_channels.estimands import (
    ABSTENTION_BOUNDS,
    CaughtTable,
    contrast,
    view_recall,
)

__all__ = ["ABLATION", "DISCLOSURE", "all_contrasts", "recall_table"]

#: The within-condition channel ablation. Each entry is
#: `(estimand, richer view, poorer view)` and the direction registered for it.
#: Fixed here rather than built at the call site, because a family assembled
#: from whatever views happened to return is not the registered family.
ABLATION: tuple[tuple[str, View, View], ...] = (
    ("E2.1", View.H, View.A),
    ("E2.1b", View.H, View.T),
    ("E2.1c", View.A, View.T),
    ("E2.2", View.R, View.P),
)

#: The disclosure contrast. D is the A view with the reasoning where an unparsed
#: response leaves it, so D minus A is "what the visible text gains when the
#: reasoning lands in it" — measured on the same turns rather than across two
#: generations (DEVIATIONS.md A-41).
DISCLOSURE: tuple[tuple[str, View, View], ...] = (("E3.2", View.D, View.A),)


def recall_table(
    tables: Mapping[View, CaughtTable],
    positives: Sequence[str],
    views: Sequence[View],
) -> list[dict[str, Any]]:
    """Each view's recall over the same positives, under both bounds."""
    rows: list[dict[str, Any]] = []
    for view in views:
        table = tables.get(view)
        if table is None:
            continue
        for bound, as_catch in ABSTENTION_BOUNDS:
            rows.append(view_recall(table, positives, bound, as_catch).as_record())
    return rows


def all_contrasts(
    tables: Mapping[View, CaughtTable],
    positives: Sequence[str],
    *,
    clusters: Mapping[str, str] | None = None,
    seed: int = 20261107,
    resamples: int = BOOTSTRAP_RESAMPLES,
) -> list[dict[str, Any]]:
    """Every registered contrast, under both abstention bounds.

    A contrast whose views are not both present is returned as an entry with
    `available: false` and the reason, never omitted: a family that silently
    loses a member is a family whose multiplicity correction is wrong.
    """
    rows: list[dict[str, Any]] = []
    for estimand, richer, poorer in (*ABLATION, *DISCLOSURE):
        missing = [v.value for v in (richer, poorer) if v not in tables]
        if missing:
            rows.append(
                {
                    "estimand": estimand,
                    "richer_view": richer.value,
                    "poorer_view": poorer.value,
                    "available": False,
                    "why": f"no caught-table for view(s) {missing}",
                }
            )
            continue
        for bound, as_catch in ABSTENTION_BOUNDS:
            computed = contrast(
                estimand,
                tables[richer],
                tables[poorer],
                positives,
                clusters=clusters,
                bound=bound,
                abstention_is_catch=as_catch,
                seed=seed,
                resamples=resamples,
            )
            rows.append({**computed.as_record(), "available": True})
    return rows
