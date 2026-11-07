"""The record writer: one chokepoint that scrubs, validates and writes atomically."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from channels_v2.provenance import utc_now
from channels_v2.records import RECORD_TYPES, write_v2_record


def _minimal_wp_env_record() -> dict[str, object]:
    """The smallest record the v5 `wp_env` branch accepts."""
    return {
        "record_type": "wp_env",
        "schema_version": "5.0",
        "work_package": "WP-ENV",
        "run_id": "wp-env-test",
        "written_utc": utc_now(),
    }


def test_a_record_must_name_a_known_type(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="record_type"):
        write_v2_record({"n": 1}, tmp_path / "record.json")
    with pytest.raises(ValueError, match="record_type"):
        write_v2_record({"record_type": "wp9_invented"}, tmp_path / "record.json")


def test_a_covered_record_validates_on_the_way_to_disk(tmp_path: Path) -> None:
    path = write_v2_record(_minimal_wp_env_record(), tmp_path / "record.json")
    assert json.loads(path.read_text(encoding="utf-8"))["record_type"] == "wp_env"


def test_an_invalid_covered_record_is_refused_and_nothing_is_written(
    tmp_path: Path,
) -> None:
    """A record nobody can validate would be read as evidence anyway."""
    bad = _minimal_wp_env_record() | {"written_utc": "last Tuesday"}
    target = tmp_path / "record.json"
    with pytest.raises(jsonschema.ValidationError):
        write_v2_record(bad, target)
    assert not target.exists()


def test_an_unknown_field_is_refused_rather_than_silently_stored(
    tmp_path: Path,
) -> None:
    """The wp_env branch sets additionalProperties false, so a typo is a failure."""
    with pytest.raises(jsonschema.ValidationError):
        write_v2_record(
            _minimal_wp_env_record() | {"verifcation": {}}, tmp_path / "record.json"
        )


@pytest.mark.parametrize("record_type", RECORD_TYPES)
def test_every_declared_record_type_is_writable_with_an_explicit_opt_out(
    record_type: str, tmp_path: Path
) -> None:
    """A work package in progress may write before its branch exists — visibly.

    `tests/v2/test_schema_v5.py` fails on any record under results/v2/ that no
    branch claims, so the opt-out cannot survive a merge.
    """
    path = write_v2_record(
        {"record_type": record_type}, tmp_path / "record.json", validate=False
    )
    assert json.loads(path.read_text(encoding="utf-8"))["record_type"] == record_type


def test_the_writer_scrubs_on_the_way_to_disk(tmp_path: Path) -> None:
    """The regression: a provider's 401 body must not reach results/v2/."""
    path = write_v2_record(
        _minimal_wp_env_record()
        | {
            "verification": {
                "openai": {"error": "bad key sk-proj-" + "a" * 48}
            }
        },
        tmp_path / "record.json",
    )
    text = path.read_text(encoding="utf-8")
    assert "sk-proj-" not in text
    assert "<redacted>" in text


def test_scrubbing_happens_before_validation(tmp_path: Path) -> None:
    """What is validated must be what lands on disk, not a pre-scrub draft."""
    record = _minimal_wp_env_record() | {"spec_section": "3a sk-or-v1-" + "c" * 64}
    path = write_v2_record(record, tmp_path / "record.json")
    assert "sk-or-v1-" not in path.read_text(encoding="utf-8")
