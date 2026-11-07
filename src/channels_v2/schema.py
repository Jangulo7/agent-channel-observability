"""Schema v5: one branch per v2 record type, and the manifest that must accompany it.

v1's schema (`results/record_schema.json`, version 4.2) is left untouched, because
ground rule 1 freezes it: the v1 records must keep validating against the schema
they were published with. v5 is a separate document that describes only the v2
record types, and it carries the same discipline v1's 4.2 introduced — a new
record shape needs a new branch and an entry in `SCHEMA_COVERED_RECORDS`, so a
record cannot arrive unvalidated by omission.

Two guards, not one. `validate_record` refuses a record the schema cannot route;
`unaccounted_records` refuses a *file* under `results/v2/` that no branch claims.
The first catches a malformed record, the second catches a record nobody thought
to validate, and only the second would have caught the v2 records that landed
under `results/` before this module existed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from channels_v2.provenance import REPO_ROOT

SCHEMA_VERSION = "5.0"
SCHEMA_PATH = REPO_ROOT / "results" / "v2" / "record_schema_v5.json"
RESULTS_V2 = REPO_ROOT / "results" / "v2"

#: Records under results/v2/ that a schema branch describes, relative to
#: results/v2/. Explicit rather than a glob, for v1's reason: a glob would let a
#: new record shape land unvalidated.
SCHEMA_COVERED_RECORDS: tuple[str, ...] = ("env/record.json",)

#: Every run manifest, matched by name wherever it sits. Manifests are covered by
#: their own branch rather than listed one by one, because there is exactly one
#: shape and one per run directory; the pattern is the coverage statement.
MANIFEST_NAME = "manifest.json"

#: Files under results/v2/ that are deliberately outside the record schema, with
#: the reason. Kept short on purpose: an exemption is a decision, not a default.
SCHEMA_EXEMPT_RECORDS: tuple[str, ...] = ()

#: The spend ledger (§3, §13). One JSON object per line, append-only, so it is
#: not a `.json` document and the record guard does not reach it; it has its own
#: branch and its own check in `tests/v2/test_schema_v5.py`.
LEDGER_NAME = "budget_ledger.jsonl"


def record_schema(path: Path = SCHEMA_PATH) -> dict[str, Any]:
    """Load the v5 schema, raising if it is absent."""
    if not path.is_file():
        raise FileNotFoundError(f"v5 schema not found at {path}")
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


def validate_record(record: Mapping[str, Any], path: Path = SCHEMA_PATH) -> None:
    """Validate `record` against the v5 schema, raising on any violation."""
    import jsonschema

    jsonschema.validate(instance=dict(record), schema=record_schema(path))


def branch_schema(name: str, path: Path = SCHEMA_PATH) -> dict[str, Any]:
    """Return a standalone schema that validates against one `$defs` branch.

    The branch cannot simply be lifted out: its `$ref`s are rooted at `#`, so a
    lifted `{"$ref": "#/$defs/utc"}` points at nothing and jsonschema raises
    PointerToNowhere. Keeping `$defs` at the root and pointing the root itself at
    the branch preserves every reference.
    """
    document = record_schema(path)
    if name not in document["$defs"]:
        raise KeyError(f"{name!r} is not a branch of schema {SCHEMA_VERSION}")
    return {
        "$schema": document["$schema"],
        "$defs": document["$defs"],
        "$ref": f"#/$defs/{name}",
    }


def validate_ledger_line(line: Mapping[str, Any], path: Path = SCHEMA_PATH) -> None:
    """Validate one line of the spend ledger against its schema branch."""
    import jsonschema

    jsonschema.validate(instance=dict(line), schema=branch_schema("ledger_line", path))


def unaccounted_records(root: Path = RESULTS_V2) -> list[str]:
    """Return every JSON file under `root` that no branch or exemption claims.

    The schema document itself and every `manifest.json` are accounted for by
    construction. Everything else must be named in one of the two tuples above.
    """
    if not root.is_dir():
        return []
    accounted = {
        (root / name).resolve()
        for name in (*SCHEMA_COVERED_RECORDS, *SCHEMA_EXEMPT_RECORDS)
    }
    accounted.add(SCHEMA_PATH.resolve())
    return sorted(
        str(path.relative_to(root))
        for path in root.rglob("*.json")
        if path.name != MANIFEST_NAME and path.resolve() not in accounted
    )
