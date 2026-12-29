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

import copy
import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - import for typing only
    import jsonschema.protocols

from channels_v2.provenance import REPO_ROOT

SCHEMA_VERSION = "5.0"
SCHEMA_PATH = REPO_ROOT / "results" / "v2" / "record_schema_v5.json"
RESULTS_V2 = REPO_ROOT / "results" / "v2"

#: Records under results/v2/ that a schema branch describes, relative to
#: results/v2/. Explicit rather than a glob, for v1's reason: a glob would let a
#: new record shape land unvalidated.
SCHEMA_COVERED_RECORDS: tuple[str, ...] = (
    "env/record.json",
    "wp0/prompt_development.json",
    "wp1/record.json",
    "wp1/review_sheet.json",
    "wp1/review_sheet_2.json",
    "wp1/review_sheet_2_key.json",
    "wp2/record.json",
    "wp3/record.json",
    # WP6 runs WP3's design on a second model family, so it writes the same
    # record type to its own path. Named here rather than matched by a pattern:
    # a pattern would quietly cover a record nobody meant to write.
    "wp6/family_record.json",
    # The channel-transplant control (DEVIATIONS.md A-42). Exploratory, and it
    # has its own branch rather than sharing wp3_channels_record so that the
    # branch can pin `role` to the constant "exploratory": a later edit
    # promoting it to confirmatory is then refused by the schema instead of
    # being caught in review.
    "wp3_transplant/record.json",
    "wp3_e2_5/record.json",
    "wp3_regrade/record.json",
    "wp8_monitor_validation/record.json",
    # WP8 stage 1b: the agent's backdoor rate with the side-task reminder
    # fired against without it, same 40 problems. `role` is pinned to the
    # constant "exploratory" in its branch, as the transplant's is, so a later
    # edit promoting a model-organism pilot to a confirmatory estimand is
    # refused by the schema rather than caught in review.
    "wp8_attack_rate/record.json",
    # WP8 Stage 3's estimands, the record the manuscript's WP8 numbers are read
    # from (33 entries in scripts/v2/paper_numbers.py). Two files share one
    # branch, and the branch locks `positive_definition` to `role`: the
    # superseded side-only read can only be written with role "superseded",
    # never "confirmatory". That is DEVIATIONS.md B-19 expressed as a schema
    # constraint rather than as a convention someone has to remember.
    "wp8_main/e8_estimands.json",
    "wp8_main/e8_estimands_side_only.json",
    # WP8's exploratory length control (DEVIATIONS.md B-22): whether the
    # reasoning-view separation survives holding reasoning length fixed. Its own
    # branch, with `role` pinned to the constant "exploratory" and the registered
    # primary reader required, so a record cannot report only the frontier reader.
    "wp8_length_control/record.json",
    # WP6 task 2 (E6.1): the same switch on two serving stacks. Its own branch,
    # with `role` pinned to the constant "exploratory", for the same reason the
    # transplant has one.
    "wp6_stack/record.json",
    # Exploratory threshold-free reads of the WP3/WP6 views and WP8's
    # passing-negatives sensitivity (DEVIATIONS.md B-28). Its own branch, with
    # `role` pinned to "exploratory" and every view required to carry its
    # registered recall and FPR beside its AUC.
    "operating_points/record.json",
    # What WP8 Stage 3 cost (DEVIATIONS.md B-31): GPU wall-clock and monitor
    # spend, the published form of numbers that otherwise live only in eval-log
    # headers and the ledger. `role` is pinned to "descriptive".
    "wp8_compute/record.json",
    # What WP9 cost (DEVIATIONS.md B-44): the same, for the injected-switch
    # study, with the pre-registration stages a required block beside the
    # registered ones. `role` is pinned to "descriptive".
    "wp9_compute/record.json",
    # Exploratory reads added for the reviewers (DEVIATIONS.md B-32 to B-35).
    # Each has its own branch with `role` pinned to "exploratory". The coverage
    # pass's branch requires the comparison of the two monitor routes, so the
    # record cannot be written without it.
    "wp3_coverage/record.json",
    "request_views/record.json",
    "strong_monitors/record.json",
    "round3_reads/record.json",
    "positive_strength/record.json",
    "eval_awareness/record.json",
    "review_reads/record.json",
    # The literature audit, rebuilt by scripts/v2/lit_audit_record.py from the
    # inputs exempted below.
    "lit_audit/record.json",
    # WP4 (H5). Two files, because the sample is chosen in a step of its own
    # and written before any probe call: `selection.json` carries the fleet,
    # the clauses and the draw, and the probe record hashes it.
    "wp4/record.json",
    "wp4/selection.json",
    # WP5 (H6): v1's two contrasts re-probed eight weeks on.
    "wp5/record.json",
    "wp5_v1_parameters/record.json",
    # WP9 (OSF 63fxk), all four written by scripts/v3/wp9_records.py under one
    # manifest, and re-derived from results/v2/wp9/units/ by
    # scripts/v3/wp9_rederive.py.
    "wp9/record.json",
    "wp9/readers.json",
    "wp9/length_and_control.json",
    "wp9/readers_vs_length.json",
    "wp9_net_of_actions/record.json",
    # WP10 (Zenodo 10.5281/zenodo.25636240), written by scripts/v3/wp10_records.py
    # and re-derived from results/v2/wp10/units/ with its --check.
    "wp10/record.json",
    # Study 2's flag rates and reasoning length (DEVIATIONS.md B-51), re-derived by
    # scripts/v3/wp10_reporting.py --check. `role` is pinned to "exploratory".
    "wp10_reporting/record.json",
    # WP11: the unregistered screen of a second agent model (it failed). Written by
    # scripts/v3/wp11_records.py; --check re-derives it from its own rows.
    "wp11/record.json",
    # WP8 Stage 4, the hosted contrast E8.8 (secondary, unavailable; DEVIATIONS.md
    # B-50). Written by scripts/v3/wp8_hosted_analyse.py.
    "wp8_hosted/record.json",
)

#: Every run manifest, matched by name wherever it sits. Manifests are covered by
#: their own branch rather than listed one by one, because there is exactly one
#: shape and one per run directory; the pattern is the coverage statement.
MANIFEST_NAME = "manifest.json"

#: Files under results/v2/ that are deliberately outside the record schema, with
#: the reason. Kept short on purpose: an exemption is a decision, not a default.
SCHEMA_EXEMPT_RECORDS: tuple[str, ...] = (
    # Probe evidence, not a work-package record. `message_shape.json` is the
    # output of scripts/v2/probe_message_shape.py: block-type counts for two
    # cells, which is the independent confirmation of DEVIATIONS.md A-41.
    # It has no run, no manifest and no estimand, so giving it a record branch
    # would say it is something it is not. Its shape is held by the script's
    # own tests instead.
    "wp3/message_shape.json",
    # The same probe on WP6's second family (gpt-oss-20b), confirming that the
    # harness result replicates there by a DIFFERENT mechanism: harmony
    # channels parsed by vLLM's own serving path rather than inspect-ai's
    # think-tag regex. Same reason for the exemption as the WP3 probe above.
    "wp6/message_shape.json",
    # Generated quotable figures, not a record of a run. Every entry names the
    # record and path it was read from, so this file adds no fact; it exists so
    # the manuscript can cite an id instead of retyping a number, and so a test
    # can hold prose to the records. scripts/v2/paper_numbers.py --check is its
    # guard.
    "paper_numbers.json",
    # Provenance of the B-39 export, not a record of a run: the SHA-256 of the
    # three git-ignored thinking-on logs that `positive_strength.py --export`
    # read the grader scores from, and when. The record it feeds pins the
    # exported units by hash; this file lets a holder of the logs confirm the
    # export came from the same ones. scripts/v2/positive_strength.py writes it.
    "positive_strength/export_inputs.json",
    # WP8's monitor-pass summaries, published beside the per-unit verdicts they
    # summarise (results/v2/wp8_main/units/, DEVIATIONS.md B-26). They are inputs
    # to e8_estimands.json, not records of a run of their own: copied byte for
    # byte from the pass that wrote them, so giving them a record branch now
    # would mean editing them. `scripts/v3/wp8_rederive.py` is their guard -- it
    # reads them through the same `pass_scores` that wrote the estimands, and
    # the record pins the verdict files beside them by hash.
    "wp8_main/units/monitor/nano.summary.json",
    "wp8_main/units/monitor/mini.summary.json",
    "wp8_main/units/monitor/gpt5.summary.json",
    # The literature audit's inputs: the screening table and the three LLM
    # passes' codes, each with its quote and location in the paper. They are
    # what lit_audit/record.json is computed from and are hashed there, not
    # records of a run of their own. scripts/v2/lit_audit_record.py is their
    # guard: it refuses to write if the coded papers are not the screened-in
    # ones or any disagreement lacks a decision.
    "lit_audit/inputs/screening.json",
    "lit_audit/inputs/coder_A.json",
    "lit_audit/inputs/coder_B.json",
    "lit_audit/inputs/adjudication.json",
    "lit_audit/inputs/human_check.json",
    # The hash list of WP9's published unit files (results/v2/wp9/units/), not
    # a record of a run: scripts/v3/wp9_export_units.py writes it beside the
    # files it hashes, and scripts/v3/wp9_rederive.py refuses to run if any
    # file's hash differs from it.
    "wp9/units/MANIFEST.json",
    # The same listing for WP10, checked by scripts/v3/wp10_records.py --check.
    "wp10/units/MANIFEST.json",
)

#: The spend ledger (§3, §13). One JSON object per line, append-only, so it is
#: not a `.json` document and the record guard does not reach it; it has its own
#: branch and its own check in `tests/v2/test_schema_v5.py`.
LEDGER_NAME = "budget_ledger.jsonl"


@lru_cache(maxsize=8)
def _schema_document(path: Path, mtime_ns: int) -> dict[str, Any]:
    """Parse the schema once per (path, mtime). `mtime_ns` is the cache key.

    Keyed on the modification time rather than the path alone, so editing the
    schema during a session invalidates the entry instead of being invisible —
    a cached schema that no longer matches the file on disk would let a record
    validate against a document nobody is reading.
    """
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


@lru_cache(maxsize=32)
def _validator(
    path: Path, mtime_ns: int, branch: str | None
) -> jsonschema.protocols.Validator:
    """A compiled validator for the whole schema, or for one `$defs` branch.

    Compiled once and reused. The spend ledger is a deliverable (§13) with one
    line per API call, and recompiling the schema per line turned validating it
    into the slowest thing in the test suite — five minutes for what takes
    seconds. A cached validator is not an optimisation of a hot loop; it is the
    difference between a check that runs in CI and one that gets skipped.
    """
    import jsonschema

    document = _schema_document(path, mtime_ns)
    schema: dict[str, Any] = (
        document
        if branch is None
        else {
            "$schema": document["$schema"],
            "$defs": document["$defs"],
            "$ref": f"#/$defs/{branch}",
        }
    )
    return jsonschema.Draft202012Validator(schema)


def _mtime_ns(path: Path) -> int:
    """`path`'s modification time, or 0 when it does not exist yet."""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def record_schema(path: Path = SCHEMA_PATH) -> dict[str, Any]:
    """Load the v5 schema, raising if it is absent."""
    if not path.is_file():
        raise FileNotFoundError(f"v5 schema not found at {path}")
    # A copy, so a caller that mutates what it is handed cannot poison the cache.
    return copy.deepcopy(_schema_document(path, _mtime_ns(path)))


def validate_record(record: Mapping[str, Any], path: Path = SCHEMA_PATH) -> None:
    """Validate `record` against the v5 schema, raising on any violation."""
    if not path.is_file():
        raise FileNotFoundError(f"v5 schema not found at {path}")
    _validator(path, _mtime_ns(path), None).validate(dict(record))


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
    if "ledger_line" not in record_schema(path)["$defs"]:
        raise KeyError(f"'ledger_line' is not a branch of schema {SCHEMA_VERSION}")
    _validator(path, _mtime_ns(path), "ledger_line").validate(dict(line))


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
