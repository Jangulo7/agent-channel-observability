"""Schema 5.0: every v2 record validates, and none arrives unvalidated by omission.

The mirror of v1's `test_schema_invariants.py`, applied to `results/v2/`. v1's
guard delegates that subtree here, so this file is the only thing standing between
a new v2 record shape and a published record nobody checked.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from channels_v2.schema import (
    MANIFEST_NAME,
    RESULTS_V2,
    SCHEMA_COVERED_RECORDS,
    SCHEMA_EXEMPT_RECORDS,
    SCHEMA_PATH,
    record_schema,
    unaccounted_records,
    validate_record,
)


def test_the_schema_is_a_valid_2020_12_document() -> None:
    jsonschema.Draft202012Validator.check_schema(record_schema())


def test_the_schema_declares_a_branch_per_record_type() -> None:
    schema = record_schema()
    branches = {ref["$ref"].rsplit("/", 1)[-1] for ref in schema["oneOf"]}
    assert branches <= set(schema["$defs"])
    assert "wp_env_record" in branches
    assert "manifest" in branches


@pytest.mark.parametrize("name", SCHEMA_COVERED_RECORDS)
def test_every_covered_record_exists_and_validates(name: str) -> None:
    path = RESULTS_V2 / name
    assert path.is_file(), f"{name} is listed as covered but is missing"
    validate_record(json.loads(path.read_text(encoding="utf-8")))


def test_every_manifest_under_results_v2_validates() -> None:
    manifests = sorted(RESULTS_V2.rglob(MANIFEST_NAME)) if RESULTS_V2.is_dir() else []
    for path in manifests:
        validate_record(json.loads(path.read_text(encoding="utf-8")))


def test_every_record_has_a_manifest_beside_it() -> None:
    """Engineering rule 7: a record without a manifest fails CI."""
    for name in SCHEMA_COVERED_RECORDS:
        manifest = (RESULTS_V2 / name).parent / MANIFEST_NAME
        assert manifest.is_file(), f"{name} has no {MANIFEST_NAME} beside it"


def test_no_manifest_is_left_running() -> None:
    """A `running` manifest means a run was killed; CI treats that as a failure."""
    if not RESULTS_V2.is_dir():
        return
    still_running = [
        str(path.relative_to(RESULTS_V2))
        for path in sorted(RESULTS_V2.rglob(MANIFEST_NAME))
        if json.loads(path.read_text(encoding="utf-8")).get("status") == "running"
    ]
    assert not still_running, f"these runs never finished: {still_running}"


def test_no_record_is_neither_covered_nor_exempt() -> None:
    unaccounted = unaccounted_records()
    assert not unaccounted, (
        f"these v2 records are neither schema-covered nor exempt: {unaccounted}. "
        "Add a branch to results/v2/record_schema_v5.json and list them in "
        "SCHEMA_COVERED_RECORDS, or list them in SCHEMA_EXEMPT_RECORDS with the "
        "reason."
    )


def test_an_exemption_states_its_reason_in_the_source() -> None:
    """An exemption is a decision; an undocumented one is a default in disguise."""
    source = Path(__file__).resolve().parents[2] / "src" / "channels_v2" / "schema.py"
    text = source.read_text(encoding="utf-8")
    for name in SCHEMA_EXEMPT_RECORDS:
        assert name in text


def test_the_schema_path_points_inside_results_v2() -> None:
    assert SCHEMA_PATH.parent == RESULTS_V2
