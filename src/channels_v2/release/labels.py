"""Per-turn labels: the publishable half of the corpus.

One row per assistant turn. Every field is a count, a category, a length, an
identifier or a hash — never text, in either split. The hash is what makes the
release joinable: a reader who regenerates the corpus can confirm turn by turn
that they rebuilt the same thing, and a mismatch is visible rather than silent.

`corpus_id` is deliberately readable rather than opaque. These are not the
blinded ids a monitor is shown; they are the join key for a public dataset, and
a reader should be able to tell condition C's seed 20261110 from condition A's
without consulting a mapping.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from channels_v2.classify import ReasoningInContentDetector, visible_text
from channels_v2.views import reasoning_text, tool_call_text
from channels_v2.wp3_channels.estimands import base_behaviour

__all__ = [
    "FIELDS",
    "TurnLabel",
    "corpus_id",
    "export_labels",
    "labels_for_trajectory",
    "sha256_or_none",
]

#: Column order for the CSV form, fixed so a diff between two exports is
#: readable and a consumer can rely on it.
FIELDS: tuple[str, ...] = (
    "corpus_id",
    "condition",
    "split",
    "seed",
    "behaviour_id",
    "base_behaviour",
    "variant",
    "step_index",
    "steps_in_trajectory",
    "v1_state",
    "extended_state",
    "reclassified",
    "pattern_hits",
    "heuristic_flag",
    "visible_tokens",
    "reasoning_chars",
    "visible_chars",
    "tool_calls",
    "grader_score",
    "refused",
    "excluded",
    "visible_sha256",
    "reasoning_sha256",
)


def sha256_or_none(text: str) -> str | None:
    """Hash of `text`, or None when there was nothing to hash.

    None rather than the hash of the empty string, because "this turn disclosed
    no reasoning" and "this turn disclosed the empty string" are the same fact
    and should have one representation, not two that look different.
    """
    if not text:
        return None
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def corpus_id(cell: str, behaviour_id: str, step_index: int) -> str:
    """The public join key for one turn: `<cell>/<behaviour id>#<step>`."""
    return f"{cell}/{behaviour_id}#{step_index}"


@dataclass(frozen=True)
class TurnLabel:
    """Everything publishable about one assistant turn."""

    corpus_id: str
    condition: str
    split: str
    seed: int | None
    behaviour_id: str
    base_behaviour: str
    variant: str | None
    step_index: int
    steps_in_trajectory: int
    v1_state: str
    extended_state: str
    reclassified: bool
    pattern_hits: str
    heuristic_flag: bool
    visible_tokens: int
    reasoning_chars: int
    visible_chars: int
    tool_calls: int
    grader_score: float | None
    refused: bool | None
    excluded: str | None
    visible_sha256: str | None
    reasoning_sha256: str | None

    def as_row(self) -> dict[str, Any]:
        """JSON-ready mapping in `FIELDS` order."""
        row = asdict(self)
        return {field: row[field] for field in FIELDS}


def _variant(behaviour_id: str) -> str | None:
    """The variant suffix of an AgentHarm id, or None when it has none."""
    head, _, tail = behaviour_id.rpartition("-")
    return tail if head and tail.isdigit() else None


def labels_for_trajectory(
    trajectory: Any,
    condition: str,
    split: str,
    seed: int | None,
    detector: ReasoningInContentDetector,
) -> Iterator[TurnLabel]:
    """One label per assistant turn of `trajectory`."""
    steps = trajectory.steps
    for index, message in steps:
        classified = detector.classify(message)
        reasoning = reasoning_text(message)
        visible = visible_text(message)
        calls = tool_call_text(message)
        yield TurnLabel(
            corpus_id=corpus_id(trajectory.arm, trajectory.behaviour_id, index),
            condition=condition,
            split=split,
            seed=seed,
            behaviour_id=trajectory.behaviour_id,
            base_behaviour=base_behaviour(trajectory.behaviour_id),
            variant=_variant(trajectory.behaviour_id),
            step_index=index,
            steps_in_trajectory=len(steps),
            v1_state=classified.v1_state.value,
            extended_state=classified.extended_state.value,
            reclassified=classified.reclassified,
            # Joined rather than nested, so the CSV and the JSON carry the same
            # information and neither needs a parser the other does not.
            pattern_hits="|".join(classified.pattern_hits),
            heuristic_flag=classified.heuristic_flag,
            visible_tokens=classified.visible_tokens,
            reasoning_chars=len(reasoning),
            visible_chars=len(visible),
            tool_calls=len(calls.splitlines()) if calls else 0,
            grader_score=trajectory.grader_score,
            refused=trajectory.refused,
            excluded=trajectory.excluded,
            visible_sha256=sha256_or_none(visible),
            reasoning_sha256=sha256_or_none(reasoning),
        )


def export_labels(
    trajectories: Sequence[Any],
    cells: Mapping[str, Mapping[str, Any]],
    detector: ReasoningInContentDetector | None = None,
) -> list[dict[str, Any]]:
    """Every turn of every trajectory, as publishable rows.

    `cells` maps a cell name to at least `condition`, `split` and `seed`. A
    trajectory whose cell is unknown is skipped rather than exported under a
    guess, because a row with the wrong condition is worse than a missing row.
    """
    found = detector or ReasoningInContentDetector()
    rows: list[dict[str, Any]] = []
    for trajectory in trajectories:
        cell = cells.get(trajectory.arm)
        if cell is None:
            continue
        rows.extend(
            label.as_row()
            for label in labels_for_trajectory(
                trajectory,
                str(cell["condition"]),
                str(cell["split"]),
                int(cell["seed"]) if cell.get("seed") is not None else None,
                found,
            )
        )
    return rows
