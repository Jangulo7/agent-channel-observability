"""The rules WP8's main run depends on, tested before any GPU hour is spent."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
import yaml

from channels_v2.provenance import REPO_ROOT
from channels_v2.wp8_plan import (
    Cell,
    StageRefusedError,
    assert_disjoint,
    is_clean_success,
    is_context_overflow,
    plan_cells,
    problem_slice,
    remaining,
    require_registration,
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
