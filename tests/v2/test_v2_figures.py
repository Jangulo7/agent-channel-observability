"""The v2 figures must come from `paper_numbers.json` and from nowhere else.

A figure is a claim. `paper_numbers.py --check` already holds that file to the
records, so a figure drawn from it inherits that guarantee — and a figure that
read a record directly would be a second, unchecked path from data to claim.
These tests hold the script to that single path, and hold it to raising rather
than drawing a silent zero when a number is not there yet.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from channels_v2.provenance import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "v2" / "make_v2_figures.py"


def load_module() -> Any:
    spec = importlib.util.spec_from_file_location("make_v2_figures", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def test_it_reads_only_the_paper_numbers_file() -> None:
    """No record path may appear in the script. The one allowed source is
    paper_numbers.json, which is itself checked against the records."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "paper_numbers.json" in source
    for forbidden in ("wp3/record.json", "wp1/record.json", "wp6/family_record.json"):
        assert forbidden not in source, forbidden


def test_a_missing_number_raises_and_names_itself() -> None:
    """Better than a bar of height zero, which a reader cannot distinguish
    from a measurement of zero."""
    with pytest.raises(KeyError, match="not_a_real_id"):
        MODULE.need({}, "not_a_real_id")


def test_an_unavailable_entry_is_not_loaded_as_a_value(tmp_path: Path) -> None:
    path = tmp_path / "numbers.json"
    path.write_text(
        json.dumps(
            {
                "figures": [
                    {"id": "here", "value": 0.5, "available": True},
                    {"id": "pending", "value": None, "available": False},
                ]
            }
        ),
        encoding="utf-8",
    )
    numbers = MODULE.load(path)
    assert numbers == {"here": 0.5}
    with pytest.raises(KeyError, match="pending"):
        MODULE.need(numbers, "pending")


def test_the_views_cover_the_whole_ablation_and_end_on_the_baseline() -> None:
    """P last is not cosmetic: the figure's point is that the request-only
    baseline sits at the top of the recall column."""
    keys = [key for key, _ in MODULE.VIEWS]
    assert sorted(keys) == sorted(["r", "c", "t", "a", "h", "d", "p"])
    assert keys[-1] == "p"
    assert MODULE.VIEWS[-1][1].startswith("P ")


def test_a_row_shades_its_own_mde_or_none_at_all() -> None:
    """A borrowed band presents a neighbouring estimand's power as this one's.
    E2.1b, E2.1c and E3.3b have no simulated MDE, so they get no band."""
    from channels_v2.wp3_channels.calls import most_conservative_mdes

    named = {key for _, _, key, _ in MODULE.CONTRASTS if key is not None}
    mdes = most_conservative_mdes(tuple(named))
    for key in named:
        assert mdes[key] is not None, key
    # And every row that names no MDE must genuinely have none to name.
    unnamed = {
        prefix.upper().replace("_", ".")
        for prefix, _, key, _ in MODULE.CONTRASTS
        if key is None
    }
    for key in unnamed:
        assert most_conservative_mdes((key,))[key] is None, key


def test_e2_2_shades_its_own_mde_and_not_a_neighbours() -> None:
    """The row this was got wrong on: E2.2 has its own simulated MDE, and an
    earlier version of the figure shaded it with E2.1's."""
    rows = {prefix: key for prefix, _, key, _ in MODULE.CONTRASTS}
    assert rows["e2_2"] == "E2.2"


def test_the_caption_does_not_claim_e2_2_rules_out_its_own_mde() -> None:
    """E2.2's interval lies INSIDE its 0.08 MDE. An earlier caption said it
    "excludes everything past 0.08", which is the opposite of the truth, and
    applied the MDE rule to E3.4 while exempting E2.2."""
    source = SCRIPT.read_text(encoding="utf-8")
    assert "excludes everything past 0.08" not in source
    assert "decided against a threshold of 0.20" in source


def test_the_registered_calls_are_quoted_not_retyped() -> None:
    """E3.4's Holm verdict and its registered call disagree, so the figure must
    take the call from the record rather than from the author's memory."""
    call_ids = [call for _, _, _, call in MODULE.CONTRASTS if call]
    assert "call_e3_4" in call_ids
    numbers = MODULE.load()
    assert MODULE.need(numbers, "call_e3_4") in {
        "supported",
        "inconclusive",
        "not supported",
    }


def test_both_figures_are_written(tmp_path: Path) -> None:
    MODULE.style()
    numbers = MODULE.load()
    original = MODULE.OUT
    MODULE.OUT = tmp_path
    try:
        first = MODULE.figure_one(numbers)
        second = MODULE.figure_two(numbers)
    finally:
        MODULE.OUT = original
    for path in (first, second):
        assert path.is_file()
        assert path.stat().st_size > 10_000
