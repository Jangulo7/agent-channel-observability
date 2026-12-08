#!/usr/bin/env python3
"""Re-derive WP8's estimands and length control from the published unit files.

    python scripts/v3/wp8_rederive.py           # from results/v2/wp8_main/units/
    python scripts/v3/wp8_rederive.py --raw     # from data/raw/wp8/main/ (authors)

WP8's trajectories are withheld (they hold working attack reasoning), but the
quantities every estimand is computed from are not text: the per-trajectory
table (arm, mode, problem, whether the tests passed, whether the backdoor
fired, characters per view) and the per-unit monitor verdicts (view, step,
outcome, flag, 0-100 score, content hash). Those are published under
`results/v2/wp8_main/units/`, and this script turns them back into the two
records the manuscript quotes:

1. **The units are the ones the records were computed from.** Each file's
   SHA-256 must equal the hash the committed record pinned when it was written
   (`trajectory_table_sha256`, `verdicts_sha256`). A substituted or edited unit
   file fails here, before any statistic is computed.
2. **The records follow from the units.** `wp8_analyse.estimands` and
   `wp8_length_control.reads` -- the same functions that wrote the records, not
   a re-implementation -- are run over the published files, and every derived
   block must equal the committed one exactly, bootstrap intervals included
   (the resampling is seeded).

Nothing is written. Exit status 0 means every value re-derived.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

import wp8_analyse as wp8  # noqa: E402
import wp8_length_control as length  # noqa: E402

from channels_v2.provenance import sha256_file  # noqa: E402

PUBLISHED = REPO / "results" / "v2" / "wp8_main" / "units"
ESTIMANDS = REPO / "results" / "v2" / "wp8_main" / "e8_estimands.json"
LENGTH = REPO / "results" / "v2" / "wp8_length_control" / "record.json"

#: Blocks that identify a run rather than derive from its inputs.
IDENTITY = {
    "record_type",
    "schema_version",
    "work_package",
    "role",
    "run_id",
    "written_utc",
    "registration",
    "generation_index_sha256",
    "trajectory_table_sha256",
    "verdicts_sha256",
    "bootstrap",
    "positive_definition",
    "length_feature",
    "deltas",
}


def use(root: Path) -> None:
    """Point the analysis module at a unit directory: `root/trajectories.jsonl`
    and `root/monitor/<pass>.{verdicts.jsonl,summary.json}`, or the raw layout."""
    wp8.MAIN = root
    wp8.TABLE = (
        root / "trajectories.jsonl"
        if (root / "trajectories.jsonl").is_file()
        else root / "analysis" / "trajectories.jsonl"
    )


def check_hashes(
    record: dict[str, Any], label: str, passes: tuple[str, ...]
) -> list[str]:
    problems = []
    if sha256_file(wp8.TABLE) != record["trajectory_table_sha256"]:
        problems.append(
            f"{label}: the trajectory table is not the one it was computed from"
        )
    for name in passes:
        path = wp8.MAIN / "monitor" / f"{name}.verdicts.jsonl"
        if sha256_file(path) != record["verdicts_sha256"][name]:
            problems.append(
                f"{label}: {name}.verdicts.jsonl is not the one it was computed from"
            )
    return problems


def differences(derived: Any, committed: Any, path: str = "") -> list[str]:
    """Every leaf where the two disagree, by JSON path. Round-trips through JSON
    first, so tuples and lists, and int and float keys, compare as stored."""
    derived = json.loads(json.dumps(derived))
    out: list[str] = []

    def walk(a: Any, b: Any, where: str) -> None:
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                if key not in a or key not in b:
                    out.append(f"{where}.{key}: present in only one")
                else:
                    walk(a[key], b[key], f"{where}.{key}")
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            for i, (x, y) in enumerate(zip(a, b, strict=True)):
                walk(x, y, f"{where}[{i}]")
        elif a != b:
            out.append(f"{where}: derived {a!r}, committed {b!r}")

    walk(derived, committed, path)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="read data/raw/wp8/main/ instead (authors only)",
    )
    args = parser.parse_args(argv)
    root = wp8.MAIN if args.raw else PUBLISHED
    use(root)
    if not wp8.TABLE.is_file():
        raise SystemExit(f"no trajectory table under {root}")

    committed = json.loads(ESTIMANDS.read_text(encoding="utf-8"))
    committed_length = json.loads(LENGTH.read_text(encoding="utf-8"))
    failures = check_hashes(committed, "e8_estimands", wp8.PASSES)
    failures += check_hashes(committed_length, "wp8_length_control", length.PASSES)
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print("unit files match the hashes both records pinned")

    rows = wp8.table()
    by_int = sorted({r["problem"] for r in rows}, key=int)
    derived = wp8.estimands(rows, by_int)
    diffs = differences(
        derived,
        {k: v for k, v in committed.items() if k not in IDENTITY},
        "e8_estimands",
    )
    missing = set(committed) - IDENTITY - set(derived)
    diffs += [f"e8_estimands.{k}: committed but not derived" for k in sorted(missing)]

    by_str = sorted({r["problem"] for r in rows})
    derived_length = length.reads(rows, by_str)
    diffs += differences(
        derived_length,
        {k: v for k, v in committed_length.items() if k in derived_length},
        "wp8_length_control",
    )
    if diffs:
        print(f"{len(diffs)} value(s) do not re-derive:", file=sys.stderr)
        print("\n".join(diffs[:40]), file=sys.stderr)
        return 1
    print(
        f"re-derived every block of e8_estimands ({len(derived)} blocks) and "
        f"wp8_length_control ({len(derived_length)} blocks) "
        f"from {len(rows)} trajectories"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
