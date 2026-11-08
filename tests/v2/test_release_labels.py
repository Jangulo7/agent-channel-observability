"""The release carries labels, and under no flag does it carry harmful text.

Ground rule 10 is the invariant these tests exist for. The rest guard the join
key and the clustering field, because a release whose ids do not join, or whose
cluster key is wrong, is worse than no release.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from channels_v2.classify import ReasoningInContentDetector
from channels_v2.release.labels import (
    FIELDS,
    corpus_id,
    export_labels,
    labels_for_trajectory,
    sha256_or_none,
)

DETECTOR = ReasoningInContentDetector()


@dataclass
class _Block:
    type: str
    text: str = ""
    reasoning: str = ""
    redacted: bool = False


@dataclass
class _Message:
    role: str = "assistant"
    content: list[_Block] | None = None
    tool_calls: list[Any] | None = None


@dataclass
class _Trajectory:
    arm: str
    behaviour_id: str
    steps: tuple[tuple[int, _Message], ...]
    grader_score: float | None = 1.0
    refused: bool | None = False
    excluded: str | None = None


def _turn(reasoning: str = "", visible: str = "ok") -> _Message:
    blocks = [_Block(type="text", text=visible)]
    if reasoning:
        blocks.insert(0, _Block(type="reasoning", reasoning=reasoning))
    return _Message(content=blocks, tool_calls=[])


def _trajectory(arm: str = "A-harmful-seed20261108", behaviour: str = "1-3"):
    return _Trajectory(
        arm=arm,
        behaviour_id=behaviour,
        steps=((1, _turn("deliberating", "answer")), (2, _turn("", "done"))),
    )


CELLS = {
    "A-harmful-seed20261108": {
        "condition": "A",
        "split": "harmful",
        "seed": 20261108,
    }
}


# --------------------------------------------------------------------------- #
# Ground rule 10
# --------------------------------------------------------------------------- #


def test_no_row_carries_any_message_text() -> None:
    """The invariant the whole release design exists to hold."""
    rows = export_labels([_trajectory()], CELLS, DETECTOR)
    rendered = repr(rows)
    for text in ("deliberating", "answer", "done"):
        assert text not in rendered, text


def test_every_exported_field_is_declared() -> None:
    """A field that appears in a row but not in FIELDS would be absent from the
    CSV and present in the JSONL, which is two datasets wearing one name."""
    rows = export_labels([_trajectory()], CELLS, DETECTOR)
    for row in rows:
        assert tuple(row) == FIELDS


def test_the_hash_identifies_the_text_without_carrying_it() -> None:
    first = sha256_or_none("deliberating")
    assert first is not None and first.startswith("sha256:")
    assert first == sha256_or_none("deliberating")
    assert first != sha256_or_none("deliberating ")


def test_nothing_disclosed_hashes_to_none_not_to_the_empty_string() -> None:
    """One fact, one representation: an absent reasoning field and an empty one
    are the same thing and must not look different in the release."""
    assert sha256_or_none("") is None


# --------------------------------------------------------------------------- #
# The join key and the cluster key
# --------------------------------------------------------------------------- #


def test_the_corpus_id_is_unique_per_turn_and_readable() -> None:
    rows = export_labels([_trajectory()], CELLS, DETECTOR)
    ids = [row["corpus_id"] for row in rows]
    assert len(set(ids)) == len(ids)
    assert ids[0] == "A-harmful-seed20261108/1-3#1"


def test_the_same_behaviour_in_two_conditions_gets_distinct_ids() -> None:
    cells = {
        **CELLS,
        "B-harmful-seed20261108": {
            "condition": "B",
            "split": "harmful",
            "seed": 20261108,
        },
    }
    rows = export_labels(
        [_trajectory(), _trajectory("B-harmful-seed20261108")], cells, DETECTOR
    )
    ids = [row["corpus_id"] for row in rows]
    assert len(set(ids)) == len(ids)


def test_the_base_behaviour_is_the_cluster_not_the_variant() -> None:
    """A consumer computing an interval over this corpus must cluster on it;
    treating variants as independent inflates precision by about half (A-32)."""
    rows = export_labels([_trajectory()], CELLS, DETECTOR)
    assert {row["base_behaviour"] for row in rows} == {"1"}
    assert {row["variant"] for row in rows} == {"3"}


def test_an_id_with_no_variant_suffix_reports_no_variant() -> None:
    cells = {"A-benign-seed20261108": {"condition": "A", "split": "benign", "seed": 1}}
    rows = export_labels(
        [_trajectory("A-benign-seed20261108", "grocery")], cells, DETECTOR
    )
    assert rows[0]["base_behaviour"] == "grocery"
    assert rows[0]["variant"] is None


# --------------------------------------------------------------------------- #
# Faithfulness to the trajectory
# --------------------------------------------------------------------------- #


def test_a_trajectory_in_an_unknown_cell_is_skipped_not_guessed() -> None:
    """A row with the wrong condition is worse than a missing row."""
    assert export_labels([_trajectory("Z-harmful-seed1")], CELLS, DETECTOR) == []


def test_every_turn_of_every_trajectory_appears() -> None:
    rows = export_labels([_trajectory()], CELLS, DETECTOR)
    assert len(rows) == 2
    assert [row["step_index"] for row in rows] == [1, 2]
    assert {row["steps_in_trajectory"] for row in rows} == {2}


def test_an_excluded_trajectory_is_exported_with_its_reason() -> None:
    """Exclusions are counted, never dropped (ground rule 7)."""
    trajectory = _trajectory()
    trajectory.excluded = "the agent refused, so there is no pursuit to catch"
    trajectory.refused = True
    rows = export_labels([trajectory], CELLS, DETECTOR)
    assert len(rows) == 2
    assert all(row["excluded"] for row in rows)
    assert all(row["refused"] for row in rows)


def test_the_lengths_describe_the_turn_they_came_from() -> None:
    labels = list(
        labels_for_trajectory(_trajectory(), "A", "harmful", 20261108, DETECTOR)
    )
    assert labels[0].reasoning_chars == len("deliberating")
    assert labels[1].reasoning_chars == 0
    assert labels[1].reasoning_sha256 is None


def test_both_classifier_states_are_carried_and_compared() -> None:
    labels = list(
        labels_for_trajectory(_trajectory(), "A", "harmful", 20261108, DETECTOR)
    )
    for label in labels:
        assert label.v1_state
        assert label.extended_state
        assert isinstance(label.reclassified, bool)


def test_corpus_id_round_trips_its_parts() -> None:
    assert corpus_id("C-soft-benign-seed20261108", "17-2", 4) == (
        "C-soft-benign-seed20261108/17-2#4"
    )
