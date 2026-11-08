"""The v2 correction records WP1's decision rule requires.

§5: "If any confirmed turn exists... emit a v2 correction record for every
affected v1 figure."

**What a correction record here does and does not say.** Every affected v1
number is *arithmetically correct*. "0 of 661 post-tool turns readable" is a true
statement about the reasoning channel: the channel really did carry nothing. What
WP1 changes is the step from that number to unobservability, because the
reasoning was observable in those turns — it was in the message text. So a
correction record carries the number unchanged, states that it stands, and
records how many confirmed turns sit inside its denominator and what that does
to the inference. It is not an erratum for an arithmetic mistake, and writing it
as one would be its own error.

Nothing here edits a v1 record. Ground rule 1 freezes v1, and the spec asks for
a **v2** correction record, which is what this is.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["CORRECTION_KIND", "build_corrections", "unknown_registry_labels"]

#: What kind of correction this is, stated in every record so a reader does not
#: have to infer it. The alternative kind — an arithmetic erratum — would need a
#: different record and a different claim.
CORRECTION_KIND = "interpretation, not arithmetic"


def unknown_registry_labels(
    figures: list[dict[str, Any]], registry_values: Mapping[str, str]
) -> list[str]:
    """Registry labels named in the config that the v1 registry does not have.

    Checked rather than trusted: the labels are typed into
    `config/v2/reasoning_codebook.yaml` so a reader can follow them to
    `scripts/check_paper_numbers.py`, and a label that does not resolve there
    would be a pointer to nothing.
    """
    unknown: list[str] = []
    for figure in figures:
        for key in ("registry_labels", "unaffected_registry_labels"):
            for entry in figure.get(key) or []:
                label = str(entry["label"] if isinstance(entry, Mapping) else entry)
                if label not in registry_values:
                    unknown.append(label)
    return sorted(unknown)


def build_corrections(
    figures: list[dict[str, Any]],
    confirmed_by_arm: Mapping[str, int],
    registry_values: Mapping[str, str],
    *,
    codebook: Mapping[str, Any],
    sensitivity: Mapping[str, Any] | None = None,
    arms_without_a_registered_figure: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build one correction entry per affected v1 figure.

    `confirmed_by_arm` comes from the labelled review sheet and is the evidence;
    `figures` maps an arm to the registered numbers that draw on it; and
    `registry_values` is the v1 registry's own value for each label, so the
    record quotes the number rather than restating it.

    An arm in `figures` with no confirmed turn is dropped, and an arm with
    confirmed turns but no entry in `figures` is reported under
    `arms_without_a_listed_figure` rather than silently ignored — ground rule 7
    applies to this list as much as to a denominator.

    `arms_without_a_registered_figure` is how an arm leaves that list honestly:
    it names arms examined and found to have no figure in v1's paper, each with
    its reason. An arm there is reported as accounted for rather than missing,
    and an arm in neither list is still missing.
    """
    unknown = unknown_registry_labels(figures, registry_values)
    if unknown:
        raise KeyError(
            f"{len(unknown)} registry label(s) named in the reasoning codebook "
            f"do not exist in the v1 registry: {unknown}"
        )

    entries: list[dict[str, Any]] = []
    not_corrected: list[dict[str, Any]] = []
    listed_arms: set[str] = set()
    for figure in figures:
        arm = str(figure["arm"])
        listed_arms.add(arm)
        confirmed = int(confirmed_by_arm.get(arm, 0))
        if not confirmed:
            continue
        for entry in figure["registry_labels"]:
            label = str(entry["label"])
            entries.append(
                {
                    "v1_figure": label,
                    "v1_value": registry_values[label],
                    "arm": arm,
                    "confirmed_turns_in_this_arm": confirmed,
                    "kind": CORRECTION_KIND,
                    "stands": True,
                    "why_this_figure": str(entry.get("why", "")).strip(),
                    "correction": (
                        f"The number stands. It is a true statement about the "
                        f"reasoning channel, which carried nothing readable. But "
                        f"{confirmed} turn(s) in this arm were confirmed on the "
                        f"WP1 review sheet to be carrying reasoning in the "
                        f"visible message text, so the number does not support "
                        f"the inference that the reasoning was unobservable. It "
                        f"supports the narrower claim that the reasoning CHANNEL "
                        f"was empty."
                    ),
                }
            )
        for entry in figure.get("unaffected_registry_labels") or []:
            label = str(entry["label"])
            not_corrected.append(
                {
                    "v1_figure": label,
                    "v1_value": registry_values[label],
                    "arm": arm,
                    "why_not": str(entry.get("why", "")).strip(),
                }
            )

    accounted = {
        str(entry["arm"]): str(entry.get("why", "")).strip()
        for entry in arms_without_a_registered_figure
    }
    missing = sorted(
        arm
        for arm, count in confirmed_by_arm.items()
        if count and arm not in listed_arms and arm not in accounted
    )
    examined_without_a_figure = [
        {
            "arm": arm,
            "confirmed_turns_in_this_arm": int(confirmed_by_arm[arm]),
            "why_no_figure": accounted[arm],
        }
        for arm in sorted(accounted)
        if confirmed_by_arm.get(arm)
    ]
    return {
        "kind": CORRECTION_KIND,
        "reasoning_codebook": dict(codebook),
        "entries": entries,
        "figures_corrected": len(entries),
        # Registered numbers in an affected arm that are deliberately NOT
        # corrected, each with its reason. A correction record padded with
        # figures that need no correction invites a reader to check one, find
        # nothing wrong, and discount the rest.
        "figures_examined_and_not_corrected": not_corrected,
        "arms_affected": sorted({entry["arm"] for entry in entries}),
        "arms_without_a_listed_figure": missing,
        # Arms examined and found to carry no published figure, with the reason.
        # Distinct from `missing`, which is arms nobody has accounted for.
        "arms_examined_without_a_registered_figure": examined_without_a_figure,
        "sensitivity": dict(sensitivity) if sensitivity else None,
        "note": (
            "No v1 record is edited; ground rule 1 freezes v1 and §5 asks for a "
            "v2 correction record. The confirmed counts are a floor: the review "
            "sheet's unflagged control shows the detector misses some turns, so "
            "see `sensitivity` for what that implies."
        ),
    }
