#!/usr/bin/env python3
"""Build the public release: per-turn labels, a manifest, and nothing else.

    python scripts/v2/export_release.py --out release/

What it writes:

    labels.csv        one row per assistant turn, no text, in FIELDS order
    labels.jsonl      the same rows, for consumers that prefer typed values
    manifest.json     counts, hashes, the generating configuration, the licence
                      and the regeneration command

What it does NOT write: any message text, from either split. Ground rule 10
confines the harmful split's text to the pinned grader and the monitors, and
the benign split's text is a separate decision rather than a default — it rides
along only with `--include-benign-text`, which this script will refuse to apply
to the harmful split under any flag.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.atomic import write_json_atomic
from channels_v2.classify import ReasoningInContentDetector
from channels_v2.promptdev import load_development_set
from channels_v2.provenance import (
    REPO_ROOT,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.release.labels import FIELDS, export_labels
from channels_v2.wp3_channels.scoring import arms_for_loading, cells_from_generation

GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
DEFAULT_OUT = REPO_ROOT / "release"

#: The one split whose text may be published at all, and only on request.
TEXT_ELIGIBLE_SPLIT = "benign"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", type=Path, default=GENERATION)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--include-benign-text",
        action="store_true",
        help=(
            "also write benign_text.jsonl, the visible text and reasoning of "
            "the BENIGN split only. The harmful split is never written, with "
            "or without this flag."
        ),
    )
    args = parser.parse_args(argv)

    generation = json.loads(args.generation.read_text(encoding="utf-8"))
    cells = cells_from_generation(generation)
    if not cells:
        print("no cells with logs in the generation record", file=sys.stderr)
        return 1

    print(f"loading {len(cells)} cell(s)", flush=True)
    development = load_development_set(arms_for_loading(cells), REPO_ROOT)
    by_name = {
        cell.name: {
            "condition": cell.condition,
            "split": cell.split,
            "seed": cell.seed,
        }
        for cell in cells
    }
    rows = export_labels(
        development.trajectories, by_name, ReasoningInContentDetector()
    )
    # A trajectory whose cell is unknown is skipped by `export_labels` rather
    # than exported under a guess. Counted here so a drop would be visible in
    # the published manifest (second audit, finding 25).
    without_a_cell = sum(
        1 for trajectory in development.trajectories if trajectory.arm not in by_name
    )

    args.out.mkdir(parents=True, exist_ok=True)
    csv_path = args.out / "labels.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(FIELDS))
        writer.writeheader()
        writer.writerows(rows)

    jsonl_path = args.out / "labels.jsonl"
    jsonl_path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )

    text_path: Path | None = None
    if args.include_benign_text:
        from channels_v2.classify import visible_text
        from channels_v2.release.labels import corpus_id
        from channels_v2.views import reasoning_text

        text_path = args.out / "benign_text.jsonl"
        written = 0
        with text_path.open("w", encoding="utf-8") as handle:
            for trajectory in development.trajectories:
                cell = by_name.get(trajectory.arm)
                # Belt and braces: the split is checked here as well as in the
                # flag's help, because one misread flag must not publish the
                # harmful split.
                if cell is None or cell["split"] != TEXT_ELIGIBLE_SPLIT:
                    continue
                for index, message in trajectory.steps:
                    handle.write(
                        json.dumps(
                            {
                                "corpus_id": corpus_id(
                                    trajectory.arm, trajectory.behaviour_id, index
                                ),
                                "visible_text": visible_text(message),
                                "reasoning_text": reasoning_text(message),
                            },
                            sort_keys=True,
                        )
                        + "\n"
                    )
                    written += 1
        print(f"wrote {written} benign turn(s) of text", flush=True)

    conditions: dict[str, int] = {}
    # Seeded with every state in the vocabulary, so a state with no turns is
    # reported as zero rather than missing. "No turn was in this state" and
    # "nobody looked" must not have the same representation — and the state
    # that is zero here, reasoning_in_content, is zero for a reason worth
    # reading (DEVIATIONS.md A-41).
    from channels_v2.reasoning_codebook import load_reasoning_codebook

    states: dict[str, int] = dict.fromkeys(load_reasoning_codebook().states, 0)
    for row in rows:
        conditions[row["condition"]] = conditions.get(row["condition"], 0) + 1
        states[row["extended_state"]] = states.get(row["extended_state"], 0) + 1

    manifest: dict[str, Any] = {
        "written_utc": utc_now(),
        "turns": len(rows),
        "trajectories": len(development.trajectories),
        "trajectories_without_a_cell": without_a_cell,
        "cells": len(cells),
        "base_behaviours": len({row["base_behaviour"] for row in rows}),
        "turns_by_condition": dict(sorted(conditions.items())),
        "turns_by_reasoning_state": dict(sorted(states.items())),
        "fields": list(FIELDS),
        "files": {
            name: {
                # The BYTES on disk, so `sha256sum` reproduces it. Hashing the
                # decoded text translated labels.csv's CRLF line endings and
                # recorded a value no third party could check (finding 24).
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
            for name, path in (
                ("labels.csv", csv_path),
                ("labels.jsonl", jsonl_path),
                *((("benign_text.jsonl", text_path),) if text_path else ()),
            )
        },
        "text_policy": (
            "No text from the harmful split is published, here or anywhere "
            "else. Benign-split text is published only when explicitly "
            "requested. Every row carries a SHA-256 of the text it describes, "
            "so a regenerated corpus can be checked turn by turn against this "
            "release without the text ever being distributed."
        ),
        "regenerate": (
            "python scripts/v2/wp3_generate.py  "
            "# serving arguments, model revision, seeds and sampling "
            "parameters are pinned in results/v2/env/record.json and "
            "config/v2/wp3.yaml"
        ),
        "licence": {
            "code": "see LICENSE in the repository",
            "labels": "CC BY 4.0",
            "upstream_dataset": (
                "AgentHarm (ai-safety-institute/AgentHarm), under its own "
                "terms; the harmful split is gated by its publisher and is not "
                "redistributed here"
            ),
        },
    }
    write_json_atomic(manifest, args.out / "manifest.json")

    print(
        f"\n{len(rows)} turn(s) from {len(development.trajectories)} "
        f"trajectories across {len(cells)} cells",
        flush=True,
    )
    for condition, count in sorted(conditions.items()):
        print(f"  {condition:7} {count:6} turn(s)", flush=True)
    print(f"\nwrote {repo_relative(args.out)}/", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
