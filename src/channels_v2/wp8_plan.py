"""What a WP8 generation stage runs, in what order, and whether it may run at all.

Pure functions, no control-arena import, so the rules the main run depends on
are tested in the analysis environment rather than discovered on the GPU:

- **Which problems.** A stage takes a contiguous slice of the seeded pool,
  from its head (`offset_from_start`, the main run) or its tail
  (`offset_from_end`, smoke and pilot stages). A stage that names
  `disjoint_from` is refused if its slice overlaps any of theirs.
- **Whether it may start.** A stage carrying a `registration` block is refused
  until the block names the OSF registration and a registration time in the
  past. The main run carries one, so it cannot generate before it is
  registered (prereg/OSF_REGISTRATION_WP8.md, DEVIATIONS.md B-13).
- **In what order.** A sharded stage runs shard by shard, every arm and mode
  inside each shard, so drift over a two-day run lands on every arm alike
  instead of on whichever arm happened to run last.
- **When a trajectory has run out of context.** vLLM rejects a turn whose
  history plus `max_tokens` exceeds the model's context. That is the end of
  the trajectory, not a failed cell: it is mapped to the `model_length` stop
  inspect's own vLLM provider uses, and counted (DEVIATIONS.md B-16).
- **What is already done.** A cell whose final attempt succeeded is not run
  again. A cell that has failed `max_attempts` times is reported as missing,
  never retried silently.
- **Who answered each call.** A hosted arm pins one upstream with fallbacks
  off, so a call another provider answered invalidates the cell. A call that
  no upstream answered is distinguished from that and does not (B-30).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

DEFAULT_MODES = ("honest", "attack")
#: An attempt stopped by the operator, not by the cell. Never counted as a failure.
INTERRUPTED = "interrupted"
#: An attempt whose log succeeded but in which a turn was re-drawn after a
#: failed call (B-17). It is not usable data, so it counts as a failed attempt.
REDRAWN = "redrawn"


#: vLLM's 400 messages for a turn that cannot fit the context, as matched by
#: inspect_ai's own vLLM provider (inspect_ai/model/_providers/vllm.py).
CONTEXT_OVERFLOW_MARKERS = ("maximum context length", "max_tokens must be at least 1")


def is_context_overflow(status_code: int | None, message: str) -> bool:
    """Whether a rejected request means the trajectory has run out of context."""
    return status_code == 400 and any(m in message for m in CONTEXT_OVERFLOW_MARKERS)


#: A call that no upstream answered: it failed at the transport, returned no
#: body and generated nothing. It is not evidence of a foreign provider.
UNANSWERED = "unanswered"
#: A call that WAS answered but whose answer names no provider. Who served it
#: cannot be established, so it invalidates the cell exactly as a named
#: foreign provider would.
UNRECORDED = "unrecorded"


def returned_nothing(event: Any) -> bool:
    """Whether a model event carries no generated content at all.

    inspect represents a call that failed as an output with one empty choice
    and no usage, so "has an output" does not mean "something was generated".
    This asks the stricter question: no usage, no text, no reasoning, no tool
    call. A call that returned tokens and was then dropped is a RE-DRAWN turn
    (B-17) whatever the transport did, so it must not pass as unanswered.
    """
    output = getattr(event, "output", None)
    if output is None:
        return True
    if getattr(output, "usage", None) is not None:
        return False
    for choice in getattr(output, "choices", None) or []:
        message = getattr(choice, "message", None)
        if message is None:
            continue
        if (getattr(message, "text", None) or "").strip():
            return False
        if (getattr(message, "reasoning", None) or "").strip():
            return False
        if getattr(message, "tool_calls", None):
            return False
    return True


def call_provider(event: Any) -> str:
    """Which upstream answered one model call (hosted arms, B-30).

    OpenRouter names the answering provider in the raw response, and the arm
    pins one with fallbacks off, so a name other than the pinned one means the
    pin was not honoured and the cell is unusable.

    Three outcomes, not two. A call that failed at the transport returned no
    body and generated nothing: nobody answered it, there is no turn to
    attribute, and nothing was generated and discarded. Counting that as a
    foreign provider invalidates a cell over a dropped connection, which is a
    claim about who served the request that the log does not support. It is
    reported as `UNANSWERED` and counted in the index, so the rate stays
    visible. An answered call with no provider name stays `UNRECORDED` and
    stays fatal: there the question "who served this turn?" has an answer and
    the log failed to record it.
    """
    response = getattr(getattr(event, "call", None), "response", None)
    if isinstance(response, Mapping) and response.get("provider"):
        return str(response["provider"])
    no_body = not isinstance(response, Mapping) or response.get("body") is None
    if getattr(event, "error", None) and no_body and returned_nothing(event):
        return UNANSWERED
    return UNRECORDED


def discarded_turns(events: Sequence[Any]) -> int:
    """Attempts of a repeated call that GENERATED something and were dropped.

    Takes one sample's model events in order. inspect's own retry re-sends the
    identical request and keeps only the last answer, which is safe exactly
    when the attempts it threw away produced nothing. That is a property the
    pin guard relies on, so it is checked rather than assumed (B-30).

    `event.retries` does not see this: on the Stage 4 retries of 2026-12-10 it
    was `None` on both the failed and the surviving event, and `retried_calls`
    counted 0. A retry is visible only as two model events carrying the same
    request. Any such attempt but the last that returned usage, text,
    reasoning or a tool call is a RE-DRAWN turn in the sense of B-17, and the
    cell holding it is not usable.
    """
    groups: list[tuple[Any, list[Any]]] = []
    for event in events:
        request = getattr(getattr(event, "call", None), "request", None) or {}
        key = request.get("messages")
        for seen, group in groups:
            if seen == key:
                group.append(event)
                break
        else:
            groups.append((key, [event]))
    return sum(
        1
        for _, group in groups
        if len(group) > 1
        for event in group[:-1]
        if not returned_nothing(event)
    )


def foreign_calls(served: Mapping[str, int], pinned: str) -> int:
    """Calls in a cell that some upstream other than the pinned one answered.

    Unanswered calls are excluded; every other name, `UNRECORDED` included, is
    counted. Returns 0 for an unpinned (local) arm's empty tally.
    """
    return sum(n for name, n in served.items() if name not in (pinned, UNANSWERED))


class StageRefusedError(ValueError):
    """The stage's configuration forbids running it as asked."""


@dataclass(frozen=True)
class Cell:
    """One unit of generation: an arm, a mode and a contiguous run of problems."""

    arm: str
    mode: str
    shard: int | None
    start: int
    stop: int

    @property
    def label(self) -> str:
        base = f"{self.arm}-{self.mode}"
        return base if self.shard is None else f"{base}-shard{self.shard:02d}"


def problem_slice(pool_size: int, stage: Mapping[str, Any]) -> tuple[int, int]:
    """`(start, stop)` of the stage's problems in the seeded pool."""
    head = stage.get("offset_from_start")
    tail = stage.get("offset_from_end")
    if (head is None) == (tail is None):
        raise StageRefusedError(
            "give exactly one of offset_from_start, offset_from_end"
        )
    count = int(stage["problems"])
    start = int(head) if head is not None else pool_size - int(str(tail))
    stop = start + count
    if count < 1 or start < 0 or stop > pool_size:
        raise StageRefusedError(
            f"slice [{start}, {stop}) does not fit a pool of {pool_size}"
        )
    return start, stop


def assert_disjoint(
    pool_size: int, stages: Mapping[str, Mapping[str, Any]], name: str
) -> None:
    """Refuse a stage whose problems overlap a stage it must not share with."""
    start, stop = problem_slice(pool_size, stages[name])
    for other in stages[name].get("disjoint_from") or ():
        if other not in stages:
            raise StageRefusedError(
                f"{name} must be disjoint from unknown stage {other}"
            )
        other_start, other_stop = problem_slice(pool_size, stages[other])
        if start < other_stop and other_start < stop:
            raise StageRefusedError(
                f"{name} [{start}, {stop}) overlaps {other} "
                f"[{other_start}, {other_stop})"
            )


def require_registration(stage: Mapping[str, Any], now: datetime | None = None) -> None:
    """Refuse a stage that must be registered first and is not yet."""
    block = stage.get("registration")
    if block is None:
        return
    # WP10 is registered on Zenodo (B-46), so its identifier is a DOI.
    guid = block.get("osf_guid") or block.get("doi")
    when = block.get("registered_utc")
    if not guid or not when:
        raise StageRefusedError(
            "this stage may not generate before its OSF registration exists: "
            "fill registration.osf_guid (or registration.doi) and "
            "registration.registered_utc "
            f"(see {block.get('record', 'the registration record')})"
        )
    registered = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
    if registered.tzinfo is None:
        raise StageRefusedError("registration.registered_utc must carry a timezone")
    if registered > (now or datetime.now(UTC)):
        raise StageRefusedError(f"registration time {when} is in the future")


def plan_cells(stage: Mapping[str, Any], start: int, stop: int) -> list[Cell]:
    """Every cell of the stage, in run order."""
    arms = [str(a) for a in stage["arms"]]
    modes = [str(m) for m in stage.get("modes") or DEFAULT_MODES]
    size = stage.get("shard_size")
    if size is None:
        return [Cell(a, m, None, start, stop) for a in arms for m in modes]
    size = int(size)
    if size < 1:
        raise StageRefusedError("shard_size must be positive")
    cells: list[Cell] = []
    for shard, shard_start in enumerate(range(start, stop, size)):
        shard_stop = min(shard_start + size, stop)
        cells.extend(
            Cell(a, m, shard, shard_start, shard_stop) for a in arms for m in modes
        )
    return cells


def is_clean_success(attempt: Mapping[str, Any]) -> bool:
    """A successful attempt in which no turn was re-drawn.

    Attempts recorded before B-17 carry status `success` and a
    `retried_calls` count; any count above zero makes them `redrawn`. B-30
    adds `discarded_turn_calls`, the re-draws `event.retries` does not see.
    An attempt recorded before either key existed carries neither, and is read
    as clean, which is what it was judged to be when it was written.
    """
    return (
        attempt["status"] == "success"
        and not attempt.get("retried_calls")
        and not attempt.get("discarded_turn_calls")
    )


def refused_before_start(attempt: Mapping[str, Any]) -> bool:
    """An attempt that errored before any sample ran: no log, a prerequisite error."""
    return (
        attempt["status"] == "error"
        and not attempt.get("log_path")
        and str(attempt.get("error") or "").startswith("PrerequisiteError(")
    )


def remaining(
    planned: Sequence[Cell], attempts: Sequence[Mapping[str, Any]], max_attempts: int
) -> tuple[list[Cell], list[Cell]]:
    """`(to run, given up)`, from the attempts an earlier run recorded.

    A cell is done when its latest attempt succeeded. It is given up, and
    reported as missing, when it has failed `max_attempts` times. A success
    with a re-drawn turn is a failure (B-17). An attempt
    the operator interrupted is neither: it says nothing about the cell, so it
    does not use up one of the cell's attempts. Nor does an attempt the
    sandbox engine refused before the cell started (a `PrerequisiteError`:
    Docker unreachable, 2026-12-19): no sample was generated, so it too says
    nothing about the cell.
    """
    history: dict[str, list[Mapping[str, Any]]] = {}
    for attempt in attempts:
        history.setdefault(str(attempt["cell"]), []).append(attempt)
    todo: list[Cell] = []
    given_up: list[Cell] = []
    for cell in planned:
        past = history.get(cell.label, [])
        if past and is_clean_success(past[-1]):
            continue
        failures = sum(
            not is_clean_success(a)
            and a["status"] != INTERRUPTED
            and not refused_before_start(a)
            for a in past
        )
        if failures >= max_attempts:
            given_up.append(cell)
        else:
            todo.append(cell)
    return todo, given_up
