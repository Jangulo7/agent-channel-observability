"""No number reaches the manuscript by hand.

This project has twice shipped a figure that drifted from the file it came
from: a doubled `sha256:` prefix, and a confirmed-turn count frozen into the
codebook as "Six turns" that was 13 by the time it was read. Both were caught
by comparing prose to a computed file. These tests cover the generator that
makes that comparison possible for every headline figure.
"""

from __future__ import annotations

import json
import sys

import pytest

from channels_v2.provenance import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))

from paper_numbers import FIGURES, MISSING, collect, dig

OUT = REPO_ROOT / "results" / "v2" / "paper_numbers.json"


def test_every_figure_names_a_record_and_a_path() -> None:
    """A figure with no provenance is a number typed by hand with extra steps."""
    for identifier, record, path, what in FIGURES:
        assert identifier and record and path and what, identifier
        assert record.endswith(".json"), identifier
        assert len(what) > 20, identifier


def test_figure_ids_are_unique() -> None:
    ids = [figure[0] for figure in FIGURES]
    assert len(set(ids)) == len(ids)


def test_the_headline_figures_are_all_covered() -> None:
    """The numbers this paper actually leads with must each have an entry."""
    ids = {figure[0] for figure in FIGURES}
    for required in (
        "detector_precision",
        "detector_miss_rate",
        "confirmed_turns",
        "condition_c_field_populated",
        "condition_c_soft_field_populated",
        "corpus_turns",
        "e2_1_difference",
    ):
        assert required in ids, required


def test_a_missing_record_is_unavailable_not_absent() -> None:
    """A figure the manuscript cannot yet quote must say so, so an author sees
    what is outstanding instead of silently quoting nothing."""
    built = collect()
    for figure in built["figures"]:
        if not figure["available"]:
            assert figure["why"], figure["id"]
        else:
            assert "value" in figure, figure["id"]
    assert built["available"] + len(built["outstanding"]) == len(FIGURES)


def test_dig_walks_mappings_and_list_indices() -> None:
    data = {"a": {"b": [{"c": 1}, {"c": 2}]}}
    assert dig(data, "a.b.1.c") == 2
    assert dig(data, "a.b.9.c") is MISSING
    assert dig(data, "a.nope") is MISSING
    assert dig(data, "a.b.c") is MISSING


def test_the_committed_file_matches_what_the_records_say_now() -> None:
    """The --check mode, as CI runs it."""
    if not OUT.is_file():
        pytest.skip("paper numbers not generated yet")
    from paper_numbers import main

    assert main(["--check"]) == 0


def test_the_suppression_gap_is_computed_from_two_record_fields() -> None:
    """The paper's most quotable number -- 43.5 points between the two ways of
    suppressing reasoning -- must come from the record, not from prose."""
    if not OUT.is_file():
        pytest.skip("paper numbers not generated yet")
    built = json.loads(OUT.read_text(encoding="utf-8"))
    values = {
        figure["id"]: figure.get("value")
        for figure in built["figures"]
        if figure["available"]
    }
    hard = values.get("condition_c_field_populated")
    soft = values.get("condition_c_soft_field_populated")
    if hard is None or soft is None:
        pytest.skip("conditions not measured yet")
    assert hard == 0.0
    assert soft > 0.4
    assert round((soft - hard) * 100, 1) == 43.5


def test_the_corpus_has_no_content_reasoning_turns_and_says_so_as_zero() -> None:
    """Zero and absent must not look the same. A-41 is why this is zero."""
    if not OUT.is_file():
        pytest.skip("paper numbers not generated yet")
    built = json.loads(OUT.read_text(encoding="utf-8"))
    entry = next(
        figure
        for figure in built["figures"]
        if figure["id"] == "release_reasoning_in_content"
    )
    assert entry["available"], "a zero count must be reported, not omitted"
    assert entry["value"] == 0
