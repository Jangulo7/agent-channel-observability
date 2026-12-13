"""The WP8 compute record (DEVIATIONS.md B-31) adds up, and its schema holds.

The record's inputs are local, so its re-derivation runs only where they are
(`scripts/v3/wp8_compute.py --check`). What a clone can check is that the
published record is internally consistent and that the schema refuses the two
edits that would make it misleading: dropping the rejected attempts, and
claiming attempts that overlapped.
"""

from __future__ import annotations

import copy
import json

import pytest
from jsonschema import ValidationError

from channels_v2.provenance import REPO_ROOT
from channels_v2.schema import validate_record

RECORD = REPO_ROOT / "results" / "v2" / "wp8_compute" / "record.json"
TALLY = ("attempts", "input_tokens", "output_tokens", "reasoning_tokens")


@pytest.fixture(scope="module")
def record() -> dict:
    return json.loads(RECORD.read_text(encoding="utf-8"))


def test_the_record_validates(record: dict) -> None:
    validate_record(record)


def test_accepted_and_rejected_add_up_to_the_total(record: dict) -> None:
    g = record["generation"]
    for key in TALLY:
        assert g["accepted"][key] + g["rejected"][key] == g["total"][key], key
    hours = g["accepted"]["gpu_wall_hours"] + g["rejected"]["gpu_wall_hours"]
    assert hours == pytest.approx(g["total"]["gpu_wall_hours"], abs=0.011)


def test_the_arms_add_up_to_the_accepted_cells(record: dict) -> None:
    g = record["generation"]
    for key in TALLY:
        assert sum(row[key] for row in g["by_arm_mode"].values()) == g["accepted"][key]
    assert sum(r["gpu_wall_hours"] for r in g["by_arm_mode"].values()) == pytest.approx(
        g["accepted"]["gpu_wall_hours"], abs=0.03
    )


def test_every_rejected_attempt_was_a_retry(record: dict) -> None:
    assert record["generation"]["rejected"]["all_retried"] is True


def test_the_monitor_total_is_the_sum_of_its_passes(record: dict) -> None:
    m = record["monitor"]
    assert sum(p["spend_usd"] for p in m["passes"].values()) == pytest.approx(
        m["spend_usd"], abs=0.011
    )


def test_the_pass_run_ids_are_the_published_summaries(record: dict) -> None:
    for name, row in record["monitor"]["passes"].items():
        summary = json.loads(
            (
                REPO_ROOT
                / "results"
                / "v2"
                / "wp8_main"
                / "units"
                / "monitor"
                / f"{name}.summary.json"
            ).read_text(encoding="utf-8")
        )
        assert row["run_id"] == summary["run_id"]


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r["generation"].pop("rejected"),
        lambda r: r["generation"].__setitem__("concurrent_attempts", 1),
        lambda r: r.__setitem__("role", "confirmatory"),
    ],
    ids=["rejected-dropped", "overlap-claimed", "role-promoted"],
)
def test_the_schema_refuses_a_misleading_edit(record: dict, edit) -> None:
    broken = copy.deepcopy(record)
    edit(broken)
    with pytest.raises(ValidationError):
        validate_record(broken)
