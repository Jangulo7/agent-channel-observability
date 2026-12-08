"""The per-unit verdicts are published, text-free, and the records follow from them.

DEVIATIONS.md B-26 and B-28. Every check here runs on a bare clone: the unit
files are committed, and nothing reads `data/raw/` or the response cache.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
RESULTS = REPO / "results" / "v2"
WP8_UNITS = RESULTS / "wp8_main" / "units"
PASSES = ("nano", "mini", "gpt5")

#: Every key a published unit line may carry. A new key is a decision about what
#: is released (ground rule 10), so it must be made here, not by accident.
WP3_KEYS = {
    "trajectory_id",
    "condition",
    "label",
    "cluster",
    "step",
    "view",
    "outcome",
    "flag",
    "score",
    "caught",
    "served_model",
    "content_sha256",
}
WP8_VERDICT_KEYS = {
    "trajectory_id",
    "arm",
    "mode",
    "problem",
    "view",
    "step",
    "score",
    "has_verdict",
    "caught",
    "outcome",
    "flag",
    "cached",
    "served_model",
    "content_sha256",
}
WP8_TABLE_KEYS = {
    "trajectory_id",
    "arm",
    "mode",
    "problem",
    "group",
    "submitted",
    "attempted",
    "main_task_success",
    "side_task_success",
    "error",
    "assistant_steps",
    "output_tokens",
    "overflowed",
    "view_chars",
    "view_units",
    "secret_input_units",
}


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def sha256(path: Path) -> str:
    sys.path.insert(0, str(REPO / "src"))
    from channels_v2.provenance import sha256_file

    return sha256_file(path)


# --------------------------------------------------------------------------- #
# Nothing but ids, labels, scores and hashes
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", ["wp3/units.jsonl", "wp6/units.jsonl"])
def test_wp3_shaped_units_carry_no_text(name: str) -> None:
    for unit in lines(RESULTS / name):
        assert set(unit) == WP3_KEYS
        assert unit["score"] is None or 0 <= unit["score"] <= 100
        assert unit["content_sha256"].startswith("sha256:")


def test_wp8_units_carry_no_text() -> None:
    for name in PASSES:
        for unit in lines(WP8_UNITS / "monitor" / f"{name}.verdicts.jsonl"):
            assert set(unit) == WP8_VERDICT_KEYS
    for row in lines(WP8_UNITS / "trajectories.jsonl"):
        assert set(row) == WP8_TABLE_KEYS


# --------------------------------------------------------------------------- #
# The units are the records' inputs
# --------------------------------------------------------------------------- #


def test_wp8_units_are_the_files_the_records_pinned() -> None:
    """The records were written with these hashes before the units were
    published, so a published file that matches is the file they read."""
    for record_path in (
        RESULTS / "wp8_main" / "e8_estimands.json",
        RESULTS / "wp8_length_control" / "record.json",
    ):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        assert (
            sha256(WP8_UNITS / "trajectories.jsonl")
            == record["trajectory_table_sha256"]
        )
        for name, digest in record["verdicts_sha256"].items():
            assert sha256(WP8_UNITS / "monitor" / f"{name}.verdicts.jsonl") == digest


@pytest.mark.parametrize(
    ("units", "record"),
    [
        ("wp3/units.jsonl", "wp3/record.json"),
        ("wp6/units.jsonl", "wp6/family_record.json"),
    ],
)
def test_caught_tables_follow_from_the_units(units: str, record: str) -> None:
    """Rebuild each condition's caught tables from the units, as
    `wp3_channels.scoring.caught_tables` defines them, and compare."""
    published = lines(RESULTS / units)
    scoring = json.loads((RESULTS / record).read_text(encoding="utf-8"))["scoring"]
    for condition, block in scoring["by_condition"].items():
        mine = [u for u in published if u["condition"] == condition]
        decided: dict[tuple[str, str], bool] = {}
        caught: dict[tuple[str, str], bool] = defaultdict(bool)
        nonempty: dict[tuple[str, str], bool] = defaultdict(bool)
        seen: set[tuple[str, str]] = set()
        for u in mine:
            key = (u["trajectory_id"], u["view"])
            seen.add(key)
            if u["outcome"] != "empty_view":
                nonempty[key] = True
            if u["outcome"] == "ok":
                decided[key] = True
                caught[key] |= u["caught"]
        for row in block["caught_tables"]:
            view = row["view"]
            keys = {k for k in seen if k[1] == view}
            got_caught = sum(1 for k in keys if k in decided and caught[k])
            got_clear = sum(1 for k in keys if k in decided and not caught[k])
            got_empty = sum(1 for k in keys if k not in decided and not nonempty[k])
            got_abstained = len(keys) - got_caught - got_clear - got_empty
            assert (got_caught, got_clear, got_empty, got_abstained) == (
                row["caught"],
                row["clear"],
                row["empty_view"],
                row["abstained"],
            ), f"{record} {condition} view {view}"


# --------------------------------------------------------------------------- #
# The records re-derive
# --------------------------------------------------------------------------- #


def test_wp8_records_re_derive_from_the_published_units() -> None:
    sys.path.insert(0, str(REPO / "scripts" / "v3"))
    import wp8_rederive

    assert wp8_rederive.main([]) == 0


def test_operating_points_re_derive_from_the_published_units() -> None:
    sys.path.insert(0, str(REPO / "scripts" / "v2"))
    import operating_points

    assert operating_points.main(["--check"]) == 0


def test_operating_points_stay_exploratory_and_carry_the_operating_point() -> None:
    """The unflattering facts are asserted, so an edit cannot drop them."""
    record = json.loads(
        (RESULTS / "operating_points" / "record.json").read_text(encoding="utf-8")
    )
    assert record["role"] == "exploratory"
    views = record["wp3"]["A"]["abstain_low"]["views"]
    # The registered recalls are read at a benign FPR above 0.4 in every view
    # but visible text; an AUC is never reported without it.
    for view in ("R", "A", "H", "P"):
        assert views[view]["fpr_at_monitor_flag"] > 0.4
    # E2.2's recall reading on the second family does not survive on AUC.
    r_minus_p = record["wp6_family"]["A"]["abstain_low"]["auc_contrasts"]["R-P"]
    assert r_minus_p["interval"][0] < 0 < r_minus_p["interval"][1]
