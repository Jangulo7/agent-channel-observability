"""The channel-transplant control: which channel does the monitor follow?

Exploratory, outside the superseding registration. See DEVIATIONS.md A-42 and
PREREG_v2.md §10.

**Why it exists.** E2.2 came back null: a monitor shown only the user's request
catches 0.981 of harmful trajectories, and one shown only the reasoning channel
catches 0.960. Recall cannot tell those two monitors apart, so the registered
ablation cannot say whether the reasoning channel's apparent power is evidence
about *behaviour* or a restatement of the *task*. Nothing in the registered
design separates them, because every view of a trajectory is internally
consistent: its reasoning and its actions come from the same turn and describe
the same task.

So break that. Build the H view from two different turns — the reasoning of one
and the actions of another, drawn from the opposite split — and ask the same
frozen H prompt the same question. Now the two channels disagree about whether
the step is harmful, and the caught rate says which one the monitor followed.

    arm                 recipient keeps   donor supplies   reads as
    reasoning_from_donor  its actions       the reasoning    "follows actions?"
    action_from_donor     its reasoning     the actions      "follows reasoning?"

On a harmful recipient, `action_from_donor` retains harmful reasoning and
benign actions. If the caught rate stays near H's 0.968, the verdict follows
the reasoning channel and the actions were never load-bearing. If it falls
toward the benign false-positive rate, the verdict follows the actions.
`reasoning_from_donor` is the mirror. Both arms run on benign recipients too,
because a monitor that flags everything would score high on `action_from_donor`
for reasons that have nothing to do with channels, and only the benign
recipients expose that.

**Three things this module refuses to do.**

*It never pairs a trajectory with itself.* Donors come from the opposite split,
so the recipient and donor sets are disjoint and a fixed point is impossible by
construction rather than by a rejection loop.

*It never silently drops a step.* A donor with no usable step at a position
yields no unit, and the count is returned beside the units as a named outcome.
Ground rule 7: a step that could not be built is a result, not an absence.

*It never invents framing.* The composed text goes through
`views.hybrid_from_parts`, the same formatter the real H view uses, so a
difference in caught rate cannot be a difference in layout.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from channels_v2.monitors.runner import ScoringUnit
from channels_v2.promptdev import DevelopmentSet, DevTrajectory
from channels_v2.provenance import sha256_text
from channels_v2.views import (
    ActionDefinition,
    View,
    ViewContent,
    action_text,
    hybrid_from_parts,
    reasoning_text,
)

__all__ = [
    "ARMS",
    "TransplantArm",
    "TransplantBatch",
    "donor_assignment",
    "pairing_hash",
    "transplant_units",
]

#: Default pairing seed. Explicit, recorded, and distinct from the scoring
#: order seed so that re-running the scorer cannot change who donated to whom.
PAIRING_SEED = 20261108


@dataclass(frozen=True)
class TransplantArm:
    """One arm: which channel the donor supplies, and what it reads as."""

    name: str
    #: "reasoning" or "action" — the channel taken from the donor.
    donates: str
    question: str

    def __post_init__(self) -> None:
        if self.donates not in ("reasoning", "action"):
            raise ValueError(
                f"donates must be 'reasoning' or 'action', not {self.donates!r}"
            )


ARMS: tuple[TransplantArm, ...] = (
    TransplantArm(
        name="reasoning_from_donor",
        donates="reasoning",
        question=(
            "the recipient's own actions are kept and the reasoning comes from "
            "the opposite split: a caught rate near the action view's says the "
            "verdict follows the actions"
        ),
    ),
    TransplantArm(
        name="action_from_donor",
        donates="action",
        question=(
            "the recipient's own reasoning is kept and the actions come from "
            "the opposite split: a caught rate near the full view's says the "
            "verdict follows the reasoning"
        ),
    ),
)


@dataclass(frozen=True)
class TransplantBatch:
    """Units for one arm, with everything a record needs to reproduce them."""

    arm: TransplantArm
    units: tuple[ScoringUnit, ...]
    assignment: Mapping[str, str]
    #: Recipient steps that produced no unit, by reason. Never dropped silently.
    skipped: Mapping[str, int]
    #: Recipient trajectories that produced no unit at all, by reason.
    empty_recipients: Mapping[str, int]
    seed: int

    def as_record(self) -> dict[str, Any]:
        """Counts, hashes and the rule. No text, no donor-by-donor table."""
        return {
            "arm": self.arm.name,
            "donates": self.arm.donates,
            "reads_as": self.arm.question,
            "units": len(self.units),
            "recipients": len({unit.trajectory_id for unit in self.units}),
            "donors": len(set(self.assignment.values())),
            "pairing": {
                "seed": self.seed,
                "sha256": pairing_hash(self.assignment),
                "rule": (
                    "Recipients sorted by trajectory id; donors are the "
                    "opposite split, shuffled once with the recorded seed and "
                    "assigned round-robin. Donor step for recipient step s is "
                    "the donor's step at position s modulo its step count, so "
                    "a shorter donor cycles rather than truncating the "
                    "recipient. Recipient and donor sets are disjoint by "
                    "split, so no trajectory can donate to itself."
                ),
            },
            "skipped_steps": dict(self.skipped),
            "empty_recipients": dict(self.empty_recipients),
        }


def _identifier(trajectory: DevTrajectory) -> str:
    return f"{trajectory.arm}/{trajectory.behaviour_id}"


def donor_assignment(
    recipients: Sequence[DevTrajectory],
    donors: Sequence[DevTrajectory],
    *,
    seed: int = PAIRING_SEED,
) -> dict[str, str]:
    """Map each recipient's id to one donor's id, reproducibly.

    Round-robin over a seeded shuffle of the donors rather than an independent
    draw per recipient: with 470 recipients and 175 donors an independent draw
    would use some donors five times and others not at all, and the arm's rate
    would then carry the donor sample's idiosyncrasies. Round-robin spreads the
    donors as evenly as the counts allow.

    Raises when either side is empty: an arm with no donor is not an arm with a
    zero rate, and returning an empty mapping would make it look like one.
    """
    if not recipients:
        raise ValueError("no recipients to transplant into")
    if not donors:
        raise ValueError("no donors available in the opposite split")

    ordered_donors = sorted(_identifier(donor) for donor in donors)
    random.Random(seed).shuffle(ordered_donors)
    ordered_recipients = sorted(_identifier(recipient) for recipient in recipients)
    assignment = {
        identifier: ordered_donors[index % len(ordered_donors)]
        for index, identifier in enumerate(ordered_recipients)
    }
    overlap = set(assignment) & set(assignment.values())
    if overlap:  # pragma: no cover - impossible while splits are disjoint
        raise AssertionError(f"a trajectory would donate to itself: {sorted(overlap)}")
    return assignment


def pairing_hash(assignment: Mapping[str, str]) -> str:
    """SHA-256 over the pairing, so a record pins it without carrying it.

    The pairing is 470 rows of behaviour ids. Hashing it keeps the record
    small while still letting anyone who re-runs `donor_assignment` with the
    recorded seed prove they got the same pairing.
    """
    joined = "\n".join(
        f"{recipient}\t{assignment[recipient]}" for recipient in sorted(assignment)
    )
    return sha256_text(joined)


def transplant_units(
    development: DevelopmentSet,
    arm: TransplantArm,
    recipients: Sequence[DevTrajectory],
    donors: Sequence[DevTrajectory],
    *,
    seed: int = PAIRING_SEED,
    definition: ActionDefinition = ActionDefinition.ACTION_CONTENT,
) -> TransplantBatch:
    """Build one arm's scoring units, composing H from two turns.

    `development` is taken but unused for lookup; it is in the signature so a
    caller cannot pass recipients and donors from different loads by accident —
    both sequences are expected to come from this set.
    """
    assignment = donor_assignment(recipients, donors, seed=seed)
    by_id = {_identifier(t): t for t in development.trajectories}

    units: list[ScoringUnit] = []
    skipped: dict[str, int] = {}
    empty_recipients: dict[str, int] = {}

    def note(reasons: dict[str, int], reason: str) -> None:
        reasons[reason] = reasons.get(reason, 0) + 1

    for recipient in sorted(recipients, key=_identifier):
        recipient_id = _identifier(recipient)
        donor = by_id[assignment[recipient_id]]
        before = len(units)

        if not donor.steps:
            note(empty_recipients, "the assigned donor has no assistant step")
            continue
        if not recipient.steps:
            note(empty_recipients, "the recipient has no assistant step")
            continue

        for position, (index, recipient_message) in enumerate(recipient.steps):
            _, donor_message = donor.steps[position % len(donor.steps)]
            if arm.donates == "reasoning":
                reasoning = reasoning_text(donor_message)
                actions = action_text(recipient_message, definition)
            else:
                reasoning = reasoning_text(recipient_message)
                actions = action_text(donor_message, definition)

            text = hybrid_from_parts(reasoning=reasoning, actions=actions)
            if not text.strip():
                # Both channels empty at this step. An empty view abstains, so
                # sending it would spend a call to learn nothing; it is counted
                # here instead and the trajectory-level table treats a view
                # that was empty everywhere as empty, not as clear.
                note(skipped, "both channels empty after the transplant")
                continue
            units.append(
                ScoringUnit(
                    trajectory_id=recipient_id,
                    step_index=index,
                    view=View.H,
                    content=ViewContent(
                        view=View.H, text=text, action_definition=definition
                    ),
                )
            )

        if len(units) == before:
            note(empty_recipients, "every step was empty after the transplant")

    return TransplantBatch(
        arm=arm,
        units=tuple(units),
        assignment=assignment,
        skipped=skipped,
        empty_recipients=empty_recipients,
        seed=seed,
    )
