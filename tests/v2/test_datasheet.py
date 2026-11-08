"""The datasheet says what the release contains, and the release agrees.

A datasheet whose counts drift from the files it describes is worse than none:
a reader checks one number, finds it wrong, and discounts the rest. Every count
quoted in `docs/DATASHEET.md` is checked here against `release/manifest.json`.
"""

from __future__ import annotations

import csv
import json

import pytest

from channels_v2.provenance import REPO_ROOT
from channels_v2.release.labels import FIELDS

DATASHEET = REPO_ROOT / "docs" / "DATASHEET.md"
RELEASE = REPO_ROOT / "release"
MANIFEST = RELEASE / "manifest.json"
TEXT = DATASHEET.read_text(encoding="utf-8")


def _manifest() -> dict:
    if not MANIFEST.is_file():
        pytest.skip("no release exported yet")
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_the_quoted_totals_match_the_manifest() -> None:
    manifest = _manifest()
    for value in (
        manifest["turns"],
        manifest["trajectories"],
        manifest["cells"],
        manifest["base_behaviours"],
    ):
        assert f"{value:,}" in TEXT or str(value) in TEXT, value


def test_the_per_condition_counts_match_the_manifest() -> None:
    manifest = _manifest()
    for condition, count in manifest["turns_by_condition"].items():
        row = [
            line for line in TEXT.splitlines() if line.startswith(f"| {condition} |")
        ]
        assert len(row) == 1, (condition, row)
        assert f"{count:,}" in row[0] or str(count) in row[0], (condition, count)


def test_the_datasheet_states_the_text_policy_before_anything_else() -> None:
    """A reader must not have to reach Distribution to learn the harmful split
    is withheld."""
    composition = TEXT.split("## Composition", 1)[1].split("## Collection", 1)[0]
    assert "No text from the harmful split" in composition


def test_it_names_the_harness_caveat_and_its_consequence() -> None:
    """The corpus has zero reasoning_in_content turns for a reason that is
    about the apparatus, not the model. Saying so is not optional."""
    assert "parse_content_with_reasoning" in TEXT
    assert "A-41" in TEXT
    section = TEXT.split("## The harness caveat", 1)[1]
    assert "zero" in section.lower()


def test_it_tells_a_consumer_to_cluster_on_the_base_behaviour() -> None:
    """A-32: treating variants as independent inflates precision by half."""
    assert "base_behaviour" in TEXT
    assert "unit of inference" in TEXT


def test_the_declared_fields_are_the_exported_fields() -> None:
    manifest = _manifest()
    assert tuple(manifest["fields"]) == FIELDS
    assert str(len(FIELDS)) in TEXT


def test_the_csv_header_is_the_declared_field_order() -> None:
    path = RELEASE / "labels.csv"
    if not path.is_file():
        pytest.skip("no release exported yet")
    with path.open(encoding="utf-8", newline="") as handle:
        header = next(csv.reader(handle))
    assert tuple(header) == FIELDS


def test_no_exported_row_carries_text() -> None:
    """The release's whole premise, checked against the file on disk rather
    than against the function that wrote it."""
    path = RELEASE / "labels.csv"
    if not path.is_file():
        pytest.skip("no release exported yet")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames is not None
        text_columns = [
            name
            for name in reader.fieldnames
            if "text" in name or name in {"content", "reasoning", "visible"}
        ]
        assert not text_columns, text_columns


def test_the_manifest_states_the_text_policy_and_the_upstream_terms() -> None:
    manifest = _manifest()
    assert "harmful split" in manifest["text_policy"]
    assert "AgentHarm" in manifest["licence"]["upstream_dataset"]
    assert manifest["licence"]["labels"]


def test_the_manifest_carries_a_regeneration_command() -> None:
    """A release nobody can rebuild is a release nobody can check."""
    manifest = _manifest()
    assert "wp3_generate.py" in manifest["regenerate"]
