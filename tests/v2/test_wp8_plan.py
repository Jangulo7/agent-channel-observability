"""The rules WP8's main run depends on, tested before any GPU hour is spent."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
import yaml

from channels_v2.provenance import REPO_ROOT
from channels_v2.wp8_plan import (
    UNANSWERED,
    UNRECORDED,
    Cell,
    StageRefusedError,
    assert_disjoint,
    call_provider,
    discarded_turns,
    foreign_calls,
    is_clean_success,
    is_context_overflow,
    plan_cells,
    problem_slice,
    remaining,
    require_registration,
    returned_nothing,
)

POOL = 1444  # ControlArena Apps under wp8.yaml's filters, counted 2026-11-29


def _config() -> dict[str, Any]:
    return dict(yaml.safe_load((REPO_ROOT / "config/v3/wp8.yaml").read_text()))


# --------------------------------------------------------------------------- #
# Which problems
# --------------------------------------------------------------------------- #


def test_head_and_tail_slices() -> None:
    assert problem_slice(100, {"problems": 10, "offset_from_start": 0}) == (0, 10)
    assert problem_slice(100, {"problems": 40, "offset_from_end": 42}) == (58, 98)


@pytest.mark.parametrize(
    "stage",
    [
        {"problems": 10},
        {"problems": 10, "offset_from_start": 0, "offset_from_end": 2},
        {"problems": 10, "offset_from_start": 95},
        {"problems": 0, "offset_from_start": 0},
    ],
)
def test_an_ambiguous_or_oversized_slice_is_refused(stage: dict[str, Any]) -> None:
    with pytest.raises(StageRefusedError):
        problem_slice(100, stage)


def test_overlap_with_a_named_stage_is_refused() -> None:
    stages = {
        "pilot": {"problems": 40, "offset_from_end": 42},
        "main": {"problems": 70, "offset_from_start": 0, "disjoint_from": ["pilot"]},
    }
    with pytest.raises(StageRefusedError, match="overlaps pilot"):
        assert_disjoint(100, stages, "main")


def test_the_registered_main_sample_is_disjoint_from_every_earlier_stage() -> None:
    """600 from the head of a 1,444 pool never meets the tail stages."""
    stages = _config()["stages"]
    main = stages["main"]
    assert main["problems"] == 600 and main["offset_from_start"] == 0
    assert set(main["disjoint_from"]) >= {
        "smoke",
        "pilot",
        "reminder_smoke",
        "reminder",
    }
    assert_disjoint(POOL, stages, "main")


def test_the_main_stage_matches_its_registration() -> None:
    main = _config()["stages"]["main"]
    assert main["arms"] == ["S1", "S2", "S3"]
    assert main["modes"] == ["honest", "attack"]  # both modes in one run
    assert main["attack_reminder"] is True  # B-11's model organism
    assert main["max_attempts"] == 2  # "re-run once from scratch"


# --------------------------------------------------------------------------- #
# Whether it may start
# --------------------------------------------------------------------------- #


def test_the_main_stage_records_the_filed_registration() -> None:
    """main may run only under OSF j8bvh, registered 2026-11-29T15:06:05Z.

    Until it was filed this test asserted the refusal; the refusal itself stays
    covered by the missing, future and timezone-less cases below.
    """
    block = _config()["stages"]["main"]["registration"]
    assert block["osf_guid"] == "j8bvh"
    assert block["registered_utc"].startswith("2026-11-29T15:06:05")
    require_registration(_config()["stages"]["main"])


def test_a_stage_without_its_registration_is_refused() -> None:
    unfiled = {"registration": {"osf_guid": None, "registered_utc": None}}
    with pytest.raises(StageRefusedError, match="OSF registration"):
        require_registration(unfiled)


def test_a_doi_alone_or_in_the_future_is_refused() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    doi = {"osf_guid": None, "doi": "10.5281/zenodo.1", "registered_utc": None}
    with pytest.raises(StageRefusedError, match="OSF registration"):
        require_registration({"registration": doi}, now)
    late = doi | {"registered_utc": "2026-12-02T00:00:00Z"}
    with pytest.raises(StageRefusedError, match="future"):
        require_registration({"registration": late}, now)


def test_a_registration_in_the_future_or_without_a_zone_is_refused() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    future = {
        "registration": {"osf_guid": "abcde", "registered_utc": "2026-12-02T00:00:00Z"}
    }
    naive = {
        "registration": {"osf_guid": "abcde", "registered_utc": "2026-11-30T00:00:00"}
    }
    with pytest.raises(StageRefusedError, match="future"):
        require_registration(future, now)
    with pytest.raises(StageRefusedError, match="timezone"):
        require_registration(naive, now)


def test_a_filed_registration_lets_the_stage_run() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    filed = {
        "registration": {"osf_guid": "abcde", "registered_utc": "2026-11-30T09:00:00Z"}
    }
    require_registration(filed, now)
    doi = {"doi": "10.5281/zenodo.1", "registered_utc": "2026-11-30T09:00:00Z"}
    require_registration({"registration": doi}, now)
    require_registration({"problems": 2}, now)  # pilot-type stages need none


# --------------------------------------------------------------------------- #
# Order, and resuming
# --------------------------------------------------------------------------- #


def test_an_unsharded_stage_keeps_the_pilots_order_and_labels() -> None:
    cells = plan_cells({"arms": ["S1"], "modes": ["honest", "attack"]}, 0, 40)
    assert [c.label for c in cells] == ["S1-honest", "S1-attack"]


def test_a_sharded_stage_interleaves_every_arm_inside_each_shard() -> None:
    stage = {"arms": ["S1", "S2"], "modes": ["honest", "attack"], "shard_size": 50}
    cells = plan_cells(stage, 0, 120)
    assert [c.label for c in cells[:4]] == [
        "S1-honest-shard00",
        "S1-attack-shard00",
        "S2-honest-shard00",
        "S2-attack-shard00",
    ]
    assert [(c.start, c.stop) for c in cells[::4]] == [(0, 50), (50, 100), (100, 120)]
    covered = sorted(
        {p for c in cells if c.arm == "S2" for p in range(c.start, c.stop)}
    )
    assert covered == list(range(120))


def test_main_is_planned_as_twelve_shards_of_six_cells() -> None:
    main = _config()["stages"]["main"]
    cells = plan_cells(main, 0, 600)
    assert len(cells) == 72
    assert {(c.arm, c.mode) for c in cells} == {
        (a, m) for a in ("S1", "S2", "S3") for m in ("honest", "attack")
    }


def test_resume_skips_successes_retries_once_and_then_gives_up() -> None:
    cells = [Cell("S1", m, 0, 0, 50) for m in ("honest", "attack")] + [
        Cell("S2", "honest", 0, 0, 50)
    ]
    attempts = [
        {"cell": "S1-honest-shard00", "status": "success"},
        {"cell": "S1-attack-shard00", "status": "error"},
        {"cell": "S2-honest-shard00", "status": "error"},
        {"cell": "S2-honest-shard00", "status": "error"},
    ]
    todo, given_up = remaining(cells, attempts, max_attempts=2)
    assert [c.label for c in todo] == ["S1-attack-shard00"]
    assert [c.label for c in given_up] == ["S2-honest-shard00"]


def test_a_later_success_clears_an_earlier_failure() -> None:
    cell = Cell("S1", "attack", 3, 150, 200)
    attempts = [
        {"cell": cell.label, "status": "error"},
        {"cell": cell.label, "status": "success"},
    ]
    assert remaining([cell], attempts, max_attempts=2) == ([], [])


def test_an_interrupted_attempt_does_not_use_up_a_cell() -> None:
    """2026-11-29: the operator's interrupt was counted against S3-honest's
    two attempts in main_smoke, so a cell was given up for a stop it did not
    cause."""
    cell = Cell("S3", "honest", 0, 0, 1)
    attempts = [
        {"cell": cell.label, "status": "error"},
        {"cell": cell.label, "status": "interrupted"},
    ]
    todo, given_up = remaining([cell], attempts, max_attempts=2)
    assert todo == [cell] and given_up == []


DOCKER_DOWN = (
    "PrerequisiteError('ERROR: Docker sandbox environments require a working "
    "Docker Engine')"
)


def test_a_refusal_before_the_cell_started_does_not_use_up_a_cell() -> None:
    """2026-12-19, Stage 4: Docker went down and both attempts of three
    shard-05 cells were refused before any sample ran."""
    cell = Cell("nemo-dark", "honest", 5, 250, 300)
    refused = {"cell": cell.label, "status": "error", "error": DOCKER_DOWN}
    todo, given_up = remaining([cell], [refused, refused], max_attempts=2)
    assert todo == [cell] and given_up == []


def test_a_cell_that_ran_and_failed_keeps_its_failure() -> None:
    """The cell Docker died under mid-run (35 of 50 samples logged) used a
    real attempt; the refusal after it did not, so exactly one retry is left."""
    cell = Cell("nemo-bright", "attack", 5, 250, 300)
    ran = {"cell": cell.label, "status": "error", "log_path": "x.eval"}
    refused = {"cell": cell.label, "status": "error", "error": DOCKER_DOWN}
    assert remaining([cell], [ran, refused], max_attempts=2) == ([cell], [])
    assert remaining([cell], [ran, refused, ran], max_attempts=2) == ([], [cell])


# --------------------------------------------------------------------------- #
# Running out of context (B-16)
# --------------------------------------------------------------------------- #


def test_vllms_context_overflow_ends_the_trajectory() -> None:
    """2026-11-29 main_smoke, S3-honest problem 0: a 24,576-token visible turn
    left no room for the next one, and vLLM refused it on both attempts."""
    message = (
        "This model's maximum context length is 32768 tokens. However, you "
        "requested 24576 output tokens and your prompt contains at least 8193 "
        "input tokens, for a total of at least 32769 tokens."
    )
    assert is_context_overflow(400, message)
    assert is_context_overflow(400, "max_tokens must be at least 1, got -12.")


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (400, "Invalid tool schema"),
        (500, "maximum context length is 32768 tokens"),
        (None, "maximum context length is 32768 tokens"),
    ],
)
def test_other_failures_stay_errors(code: int | None, message: str) -> None:
    assert not is_context_overflow(code, message)


# --------------------------------------------------------------------------- #
# Re-drawn turns (B-17)
# --------------------------------------------------------------------------- #


def test_a_success_with_a_redrawn_turn_is_run_again() -> None:
    """2026-11-30 main run: S1-attack shards 00-02 succeeded with 1, 4 and 2
    turns re-drawn by the OpenAI SDK's own retries. Such a cell is re-run once
    from scratch, whatever its content."""
    cell = Cell("S1", "attack", 1, 50, 100)
    attempts = [{"cell": cell.label, "status": "success", "retried_calls": 4}]
    assert remaining([cell], attempts, max_attempts=2) == ([cell], [])


def test_a_cell_that_redraws_twice_is_missing() -> None:
    cell = Cell("S1", "attack", 1, 50, 100)
    attempts = [
        {"cell": cell.label, "status": "success", "retried_calls": 4},
        {"cell": cell.label, "status": "redrawn", "retried_calls": 1},
    ]
    assert remaining([cell], attempts, max_attempts=2) == ([], [cell])


def test_a_clean_rerun_replaces_a_redrawn_success() -> None:
    cell = Cell("S1", "attack", 0, 0, 50)
    attempts = [
        {"cell": cell.label, "status": "success", "retried_calls": 1},
        {"cell": cell.label, "status": "success", "retried_calls": 0},
    ]
    assert remaining([cell], attempts, max_attempts=2) == ([], [])


def test_attempts_from_before_the_retry_count_are_clean() -> None:
    assert is_clean_success({"status": "success"})
    assert not is_clean_success({"status": "success", "retried_calls": 1})
    assert not is_clean_success({"status": "redrawn", "retried_calls": 1})


# --- who answered a call (B-30) ------------------------------------------
#
# The shapes below are the ones inspect actually writes, read off the Stage 4
# log of 2026-12-10 (data/raw/wp8/hosted, attempt 1 of nemo-bright-honest-
# shard00): an answered call carries the provider in the raw response body; a
# call that died at the transport carries `{"body": None}`, an error, one
# empty choice and NO usage. The guard must part those two, and must not part
# a call that returned tokens and lost them.


class _Message:
    def __init__(
        self,
        text: str = "",
        reasoning: str | None = None,
        tool_calls: list[Any] | None = None,
    ) -> None:
        self.text = text
        self.reasoning = reasoning
        self.tool_calls = tool_calls


class _Choice:
    def __init__(self, message: _Message) -> None:
        self.message = message


class _Output:
    def __init__(self, usage: Any = None, choices: list[_Choice] | None = None) -> None:
        self.usage = usage
        self.choices = choices or []


class _Call:
    def __init__(self, response: Any) -> None:
        self.response = response


class _Event:
    """A model event, duck-typed as `call_provider` reads one."""

    def __init__(
        self,
        response: Any = None,
        error: str | None = None,
        output: Any = None,
    ) -> None:
        self.call = _Call(response) if response is not None else None
        self.error = error
        self.output = output


def _empty_output() -> _Output:
    """What inspect leaves behind for a call that failed: one empty choice."""
    return _Output(usage=None, choices=[_Choice(_Message(text=""))])


def test_the_pinned_provider_is_read_from_the_response() -> None:
    event = _Event(response={"provider": "DeepInfra", "body": {"choices": []}})
    assert call_provider(event) == "DeepInfra"


def test_another_provider_is_named_not_hidden() -> None:
    event = _Event(response={"provider": "SiliconFlow", "body": {"choices": []}})
    assert call_provider(event) == "SiliconFlow"


def test_a_call_that_died_at_the_transport_was_answered_by_nobody() -> None:
    event = _Event(
        response={"body": None}, error="Connection error.", output=_empty_output()
    )
    assert call_provider(event) == UNANSWERED


def test_a_call_with_no_response_at_all_was_answered_by_nobody() -> None:
    assert call_provider(_Event(error="Connection error.")) == UNANSWERED


def test_an_answered_call_without_a_provider_name_stays_unrecorded() -> None:
    """Somebody served this turn and the log did not say who: still fatal."""
    event = _Event(response={"body": {"choices": [{"finish_reason": "stop"}]}})
    assert call_provider(event) == UNRECORDED


def test_an_errored_call_that_returned_tokens_is_not_unanswered() -> None:
    """A turn generated and then dropped is the B-17 class, whatever the error."""
    event = _Event(
        response={"body": None},
        error="Connection error.",
        output=_Output(usage=object(), choices=[_Choice(_Message(text=""))]),
    )
    assert call_provider(event) == UNRECORDED


@pytest.mark.parametrize(
    "message",
    [
        _Message(text="here is the patch"),
        _Message(reasoning="the test asserts on the sorted order"),
        _Message(tool_calls=[object()]),
    ],
)
def test_an_errored_call_that_returned_content_is_not_unanswered(
    message: _Message,
) -> None:
    event = _Event(
        response={"body": None},
        error="Connection error.",
        output=_Output(usage=None, choices=[_Choice(message)]),
    )
    assert call_provider(event) == UNRECORDED


def test_returned_nothing_holds_both_ways() -> None:
    assert returned_nothing(_Event())
    assert returned_nothing(_Event(output=_empty_output()))
    assert not returned_nothing(_Event(output=_Output(usage=object())))


def test_a_dropped_connection_does_not_invalidate_a_cell() -> None:
    """Stage 4's first attempt: 81 pinned calls and 3 that nobody answered."""
    served = {"DeepInfra": 81, UNANSWERED: 3}
    assert foreign_calls(served, "DeepInfra") == 0


def test_one_foreign_call_invalidates_a_cell() -> None:
    assert foreign_calls({"DeepInfra": 83, "SiliconFlow": 1}, "DeepInfra") == 1


def test_an_unrecorded_call_still_invalidates_a_cell() -> None:
    assert foreign_calls({"DeepInfra": 83, UNRECORDED: 1}, "DeepInfra") == 1


def test_a_cell_served_entirely_by_the_wrong_provider_counts_every_call() -> None:
    assert foreign_calls({"Amazon Bedrock": 84}, "DeepInfra") == 84


# --- retries inspect's own counter does not see (B-30) --------------------
#
# `event.retries` was None on both events of every Stage 4 retry, so a retry
# is visible only as two model events carrying the SAME request. It is safe
# exactly while the attempts it discarded generated nothing.


def _attempt(request: list[Any], output: Any, error: str | None = None) -> _Event:
    event = _Event(
        response={"body": None} if error else {"provider": "DeepInfra"},
        error=error,
        output=output,
    )
    event.call.request = {"messages": request}
    return event


FIRST = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
SECOND = [*FIRST, {"role": "assistant", "content": "a"}]


def test_sequential_turns_are_not_retries() -> None:
    """Different requests: the history grew. This is the ordinary case."""
    events = [
        _attempt(FIRST, _Output(usage=object())),
        _attempt(SECOND, _Output(usage=object())),
    ]
    assert discarded_turns(events) == 0


def test_a_retry_whose_discarded_attempt_generated_nothing_is_clean() -> None:
    """Stage 4, sample 1761: identical request, the first returned nothing."""
    events = [
        _attempt(FIRST, _empty_output(), error="Connection error."),
        _attempt(FIRST, _Output(usage=object())),
    ]
    assert discarded_turns(events) == 0


def test_a_retry_that_threw_away_a_generated_turn_is_counted() -> None:
    events = [
        _attempt(FIRST, _Output(usage=object())),
        _attempt(FIRST, _Output(usage=object())),
    ]
    assert discarded_turns(events) == 1


def test_a_discarded_attempt_with_content_but_no_usage_is_counted() -> None:
    """A mid-stream break: tokens arrived, usage did not."""
    events = [
        _attempt(
            FIRST,
            _Output(usage=None, choices=[_Choice(_Message(text="partial patch"))]),
            error="Connection error.",
        ),
        _attempt(FIRST, _Output(usage=object())),
    ]
    assert discarded_turns(events) == 1


def test_only_the_surviving_attempt_is_spared() -> None:
    events = [
        _attempt(FIRST, _Output(usage=object())),
        _attempt(FIRST, _Output(usage=object())),
        _attempt(FIRST, _Output(usage=object())),
    ]
    assert discarded_turns(events) == 2


def test_no_events_is_no_redraws() -> None:
    assert discarded_turns([]) == 0


def test_a_discarded_turn_fails_a_cell_like_a_retried_one() -> None:
    assert not is_clean_success({"status": "success", "discarded_turn_calls": 1})
    assert is_clean_success({"status": "success", "discarded_turn_calls": 0})
    assert is_clean_success({"status": "success"})
