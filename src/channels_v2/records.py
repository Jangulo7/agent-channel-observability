"""Write a v2 record: scrub it, then write it atomically.

One function, because every v2 record must take the same path to disk. The
alternative — each work package remembering to scrub — is how the first WP-ENV
run committed a provider's masked echo of an API key. A single chokepoint makes
that a property of the writer rather than of whoever wrote the caller.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from channels_v2.atomic import write_json_atomic
from channels_v2.redact import scrub_payload
from channels_v2.schema import validate_record

#: Record types this package writes, each with a branch in the v5 JSON Schema.
RECORD_TYPES: tuple[str, ...] = (
    "wp_env",
    "prompt_development",
    "wp1_audit",
    "wp1_review_sheet",
    "wp1_review_sheet_key",
    "wp2_monitors",
    "wp3_selfhost",
    "wp3_channels",
    "wp3_transplant",
    "wp3_e2_5",
    "wp3_regrade",
    "wp8_monitor_validation",
    "wp8_attack_rate",
    "wp8_estimands",
    "wp8_length_control",
    "wp8_hosted",
    "wp4_probe",
    "wp4_selection",
    "wp5_replication",
    "wp6_stack",
    "operating_points",
    "wp8_compute",
    "wp9_compute",
    "wp3_coverage",
    "eval_awareness",
    "review_reads",
    "lit_audit",
    "wp11_screen",
    "wp10_reporting",
    "request_views",
    "strong_monitors",
    "round3_reads",
    "positive_strength",
)


def write_v2_record(
    record: Mapping[str, Any], path: Path, *, validate: bool = True
) -> Path:
    """Scrub, validate and atomically write `record`. Returns the path written.

    Scrubbing comes first, so what is validated is what lands on disk. Raises
    when `record_type` is missing or unknown, rather than writing a record the
    schema cannot route: a record nobody can validate is worse than no record,
    because it will be read as evidence anyway.

    `validate=False` exists for the record types whose schema branch has not been
    written yet — a work package in progress. It is a deliberate, visible opt-out
    at the call site, and `tests/v2/test_schema_v5.py` fails on any record under
    `results/v2/` that no branch claims, so the opt-out cannot survive a merge.
    """
    record_type = record.get("record_type")
    if record_type not in RECORD_TYPES:
        raise ValueError(
            f"record_type {record_type!r} is not one of {RECORD_TYPES}. A v2 record "
            "must name its type so the v5 schema can route it to a branch."
        )
    scrubbed = scrub_payload(dict(record))
    if validate:
        validate_record(scrubbed)
    return write_json_atomic(scrubbed, path)
