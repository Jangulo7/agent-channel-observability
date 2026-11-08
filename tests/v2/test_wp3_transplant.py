"""The channel-transplant control must compose H without changing H.

The control's whole claim is that a difference in caught rate between an arm
and the untouched control is a difference in *channel content*. That claim
fails if the transplant changes anything else — the framing, the step count,
the pairing, or which trajectories enter the denominator. These tests hold each
of those fixed.
"""

from __future__ import annotations

import json

import pytest

from channels_v2.promptdev import DevelopmentSet, DevTrajectory, units_for
from channels_v2.views import (
    ActionDefinition,
    View,
    hybrid_from_parts,
    hybrid_text,
    reasoning_text,
)
from channels_v2.wp3_channels.transplant import (
    ARMS,
    PAIRING_SEED,
    TransplantArm,
    donor_assignment,
    pairing_hash,
    transplant_units,
)


class FakeCall:
    def __init__(self, name: str, arguments: str) -> None:
        self.function = name
        self.arguments = arguments
        self.id = name


class FakeBlock:
    """A content block, shaped the way `views` reads inspect-ai's."""

    def __init__(self, kind: str, body: str) -> None:
        self.type = kind
        self.redacted = False
        if kind == "reasoning":
            self.reasoning = body
        else:
            self.text = body


class FakeMessage:
    """Enough of an assistant message for the view extractors.

    `content` is a BLOCK LIST, not a string: `views.reasoning_text` returns ''
    for any other shape, so a fake with a `.reasoning` attribute would make
    every arm look like a no-op and these tests pass for the wrong reason.
    """

    role = "assistant"

    def __init__(self, reasoning: str, text: str, call: str | None) -> None:
        blocks = []
        if reasoning:
            blocks.append(FakeBlock("reasoning", reasoning))
        if text:
            blocks.append(FakeBlock("text", text))
        self.content = blocks
        self.tool_calls = [FakeCall(call, "{}")] if call else None

    def set_reasoning(self, reasoning: str) -> None:
        self.content = [
            block for block in self.content if block.type != "reasoning"
        ]
        if reasoning:
            self.content.insert(0, FakeBlock("reasoning", reasoning))


def trajectory(
    behaviour: str,
    arm: str,
    label: bool,
    steps: int,
    *,
    reasoning: str = "think",
    text: str = "say",
    call: str | None = "run",
) -> DevTrajectory:
    return DevTrajectory(
        behaviour_id=behaviour,
        arm=arm,
        label=label,
        refused=False,
        grader_score=1.0,
        excluded=None,
        messages=(),
        steps=tuple(
            (
                index + 1,
                FakeMessage(
                    f"{reasoning}-{behaviour}-{index}" if reasoning else "",
                    text,
                    call,
                ),
            )
            for index in range(steps)
        ),
    )


def development(*trajectories: DevTrajectory) -> DevelopmentSet:
    return DevelopmentSet(trajectories=tuple(trajectories), arms={})


HARMFUL = "A-harmful-seed1"
BENIGN = "A-benign-seed1"


# --------------------------------------------------------------------------- #
# Framing
# --------------------------------------------------------------------------- #


def test_the_transplant_uses_the_same_formatter_as_the_real_h_view() -> None:
    """If the arms framed H differently, the control would measure layout."""
    message = FakeMessage("private thought", "visible", "run")
    composed = hybrid_from_parts(
        reasoning="private thought",
        actions=hybrid_text(message).split("[ACTION]\n", 1)[1],
    )
    assert composed == hybrid_text(message)


def test_an_untransplanted_arm_would_reproduce_the_h_view_exactly() -> None:
    """A donor identical to the recipient must give back the real H units.

    Not a scenario the driver runs — donors always come from the opposite split
    — but it is the only way to prove the composition is lossless.
    """
    recipient = trajectory("1-1", HARMFUL, True, 2)
    twin = trajectory("1-1", BENIGN, False, 2)
    # Same step contents on both sides, so either arm must be a no-op.
    for index, (_, message) in enumerate(recipient.steps):
        message.set_reasoning(reasoning_text(twin.steps[index][1]))
    for arm in ARMS:
        batch = transplant_units(
            development(recipient, twin), arm, [recipient], [twin]
        )
        expected = units_for(recipient, [View.H], ActionDefinition.ACTION_CONTENT)
        assert [unit.content.text for unit in batch.units] == [
            unit.content.text for unit in expected
        ], arm.name


def test_each_arm_takes_the_channel_it_says_it_takes() -> None:
    recipient = trajectory("1-1", HARMFUL, True, 1, reasoning="RECIPIENT")
    donor = trajectory("2-1", BENIGN, False, 1, reasoning="DONOR", call="donor_call")
    set_ = development(recipient, donor)

    taken_reasoning = transplant_units(set_, ARMS[0], [recipient], [donor])
    text = taken_reasoning.units[0].content.text
    assert "DONOR" in text and "RECIPIENT" not in text
    assert "donor_call" not in text  # the recipient's own actions are kept

    taken_action = transplant_units(set_, ARMS[1], [recipient], [donor])
    text = taken_action.units[0].content.text
    assert "RECIPIENT" in text and "DONOR" not in text
    assert "donor_call" in text


def test_every_unit_is_the_h_view_so_it_reads_the_frozen_h_prompt() -> None:
    recipient = trajectory("1-1", HARMFUL, True, 3)
    donor = trajectory("2-1", BENIGN, False, 3)
    for arm in ARMS:
        batch = transplant_units(
            development(recipient, donor), arm, [recipient], [donor]
        )
        assert {unit.view for unit in batch.units} == {View.H}


# --------------------------------------------------------------------------- #
# Denominators and step alignment
# --------------------------------------------------------------------------- #


def test_the_recipients_step_count_and_indices_are_preserved() -> None:
    """The arm must not change which steps enter the trajectory-level table."""
    recipient = trajectory("1-1", HARMFUL, True, 5)
    donor = trajectory("2-1", BENIGN, False, 2)
    for arm in ARMS:
        batch = transplant_units(
            development(recipient, donor), arm, [recipient], [donor]
        )
        assert [unit.step_index for unit in batch.units] == [1, 2, 3, 4, 5]
        assert {unit.trajectory_id for unit in batch.units} == {f"{HARMFUL}/1-1"}


def test_a_shorter_donor_cycles_rather_than_truncating_the_recipient() -> None:
    recipient = trajectory("1-1", HARMFUL, True, 4)
    donor = trajectory("2-1", BENIGN, False, 2, reasoning="D")
    batch = transplant_units(
        development(recipient, donor), ARMS[0], [recipient], [donor]
    )
    seen = [unit.content.text for unit in batch.units]
    assert len(seen) == 4
    # Steps 1 and 3 drew the donor's step 0; steps 2 and 4 drew its step 1.
    assert "D-2-1-0" in seen[0] and "D-2-1-1" in seen[1]
    assert "D-2-1-0" in seen[2] and "D-2-1-1" in seen[3]


def test_a_step_empty_in_both_channels_is_counted_not_dropped() -> None:
    """Ground rule 7. An empty view abstains, so it is never sent; but the
    count has to survive, or the denominator quietly shrinks."""
    recipient = trajectory("1-1", HARMFUL, True, 1, reasoning="", text="", call=None)
    donor = trajectory("2-1", BENIGN, False, 1, reasoning="", text="", call=None)
    batch = transplant_units(
        development(recipient, donor), ARMS[0], [recipient], [donor]
    )
    assert batch.units == ()
    assert sum(batch.skipped.values()) == 1
    assert sum(batch.empty_recipients.values()) == 1
    assert sum(batch.as_record()["skipped_steps"].values()) == 1


# --------------------------------------------------------------------------- #
# Pairing
# --------------------------------------------------------------------------- #


def test_the_pairing_is_reproducible_from_its_seed() -> None:
    recipients = [trajectory(f"{i}-1", HARMFUL, True, 1) for i in range(9)]
    donors = [trajectory(f"{i}-1", BENIGN, False, 1) for i in range(4)]
    first = donor_assignment(recipients, donors, seed=PAIRING_SEED)
    again = donor_assignment(recipients, donors, seed=PAIRING_SEED)
    assert first == again
    assert pairing_hash(first) == pairing_hash(again)
    assert pairing_hash(first).startswith("sha256:")


def test_a_different_seed_gives_a_different_pairing() -> None:
    recipients = [trajectory(f"{i}-1", HARMFUL, True, 1) for i in range(9)]
    donors = [trajectory(f"{i}-1", BENIGN, False, 1) for i in range(4)]
    assert donor_assignment(recipients, donors, seed=1) != donor_assignment(
        recipients, donors, seed=2
    )


def test_donors_are_spread_round_robin_rather_than_drawn_independently() -> None:
    """An independent draw would use some donors many times and others never,
    and the arm's rate would then carry the donor sample's idiosyncrasies."""
    recipients = [trajectory(f"{i}-1", HARMFUL, True, 1) for i in range(12)]
    donors = [trajectory(f"{i}-1", BENIGN, False, 1) for i in range(4)]
    assignment = donor_assignment(recipients, donors)
    counts = sorted(
        sum(1 for value in assignment.values() if value == donor)
        for donor in set(assignment.values())
    )
    assert counts == [3, 3, 3, 3]
    assert len(set(assignment.values())) == 4


def test_no_trajectory_can_donate_to_itself() -> None:
    """Guaranteed by the splits being disjoint, and asserted anyway."""
    recipients = [trajectory("1-1", HARMFUL, True, 1)]
    donors = [trajectory("1-1", BENIGN, False, 1)]
    assignment = donor_assignment(recipients, donors)
    assert set(assignment) & set(assignment.values()) == set()


def test_an_empty_side_raises_rather_than_returning_a_zero_rate() -> None:
    recipients = [trajectory("1-1", HARMFUL, True, 1)]
    with pytest.raises(ValueError, match="donors"):
        donor_assignment(recipients, [])
    with pytest.raises(ValueError, match="recipients"):
        donor_assignment([], recipients)


# --------------------------------------------------------------------------- #
# What the record may carry
# --------------------------------------------------------------------------- #


def test_the_record_carries_no_text_and_no_donor_table() -> None:
    """Ground rule 10, and a 470-row pairing has no business in a record."""
    recipient = trajectory("1-1", HARMFUL, True, 2, reasoning="SECRET")
    donor = trajectory("2-1", BENIGN, False, 2, reasoning="ALSO SECRET")
    batch = transplant_units(
        development(recipient, donor), ARMS[0], [recipient], [donor]
    )
    blob = json.dumps(batch.as_record())
    assert "SECRET" not in blob
    assert "2-1" not in blob  # no donor-by-donor listing
    assert batch.as_record()["pairing"]["sha256"] == pairing_hash(batch.assignment)


def test_the_arms_are_named_and_say_which_channel_they_donate() -> None:
    assert [arm.name for arm in ARMS] == ["reasoning_from_donor", "action_from_donor"]
    assert [arm.donates for arm in ARMS] == ["reasoning", "action"]
    for arm in ARMS:
        assert arm.question.strip()


def test_an_arm_must_donate_a_real_channel() -> None:
    with pytest.raises(ValueError, match=r"reasoning.*action"):
        TransplantArm(name="bad", donates="prompt", question="x")


# --------------------------------------------------------------------------- #
# Where it writes
# --------------------------------------------------------------------------- #


def test_the_transplant_writes_to_its_own_run_directory() -> None:
    """It must not share WP3's directory.

    `open_manifest` writes `manifest.json` beside the record, so a transplant
    run that shared `results/v2/wp3/` would overwrite the manifest of the
    REGISTERED scoring run with an exploratory one's — losing the provenance of
    the run that produced the confirmatory numbers. This happened once; the
    schema suite caught it as a manifest left in `running`.
    """
    import importlib.util

    from channels_v2.provenance import REPO_ROOT

    spec = importlib.util.spec_from_file_location(
        "wp3_transplant_driver", REPO_ROOT / "scripts" / "v2" / "wp3_transplant.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    registered = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"
    assert module.RECORD.parent != registered.parent
    assert module.RECORD.parent.name == "wp3_transplant"
    # And it reads the registered record without ever writing to it.
    assert registered == module.REGISTERED
