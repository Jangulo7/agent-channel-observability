#!/usr/bin/env python3
"""Score WP3's channel ablation and write its record (spec §7, DEVIATIONS A-34).

    python scripts/v2/wp3_score.py --step inputs   # free: did each condition work?
    python scripts/v2/wp3_score.py --step score    # refused until the prereg-v2 tag

Two steps because they differ in what they cost and what they commit to.

`inputs` reads the generated logs and measures what each condition actually did
— whether the reasoning was in the field, in the text, or nowhere. It spends
nothing, makes no monitor call, and computes no estimand. It is the premise
every contrast rests on, and if condition B turns out to have suppressed
reasoning rather than relocated it, this is where that shows up.

`score` calls the monitors over the six views and computes the contrasts. §4
holds it until the tag exists, and the tag waits on the superseding
registration being filed: the registration states that no monitor has scored
these trajectories, and scoring before it is filed would make that false.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.classify import ReasoningInContentDetector
from channels_v2.promptdev import load_development_set
from channels_v2.provenance import REPO_ROOT, open_manifest, utc_now
from channels_v2.records import write_v2_record
from channels_v2.wp3_channels.inputs import check_conditions
from channels_v2.wp3_channels.scoring import (
    arms_for_loading,
    cells_from_generation,
)

PREREG_TAG = "prereg-v2"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
RECORD = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"


def prereg_tag() -> str | None:
    """The commit the tag points at, or None when the tag does not exist."""
    try:
        done = subprocess.run(
            ["git", "rev-parse", f"{PREREG_TAG}^{{commit}}"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:  # pragma: no cover - git missing
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step",
        action="append",
        choices=["inputs", "score"],
        help="run only these steps; repeatable. Default: inputs (free).",
    )
    parser.add_argument("--generation", type=Path, default=GENERATION)
    parser.add_argument("--record", type=Path, default=RECORD)
    args = parser.parse_args(argv)
    steps = args.step or ["inputs"]

    tag = prereg_tag()
    if "score" in steps and tag is None:
        print(
            f"refusing to score: the {PREREG_TAG} tag does not exist. §4 says "
            "nothing in WP2 to WP5 may make a confirmatory call until it does. "
            "The tag waits on the superseding registration being filed, because "
            "that registration states no monitor has scored these trajectories.",
            file=sys.stderr,
        )
        return 2

    generation = json.loads(args.generation.read_text(encoding="utf-8"))
    cells = cells_from_generation(generation)
    if not cells:
        print("no cells with logs in the generation record", file=sys.stderr)
        return 1

    record: dict[str, Any] = {}
    if args.record.is_file():
        record = json.loads(args.record.read_text(encoding="utf-8"))

    manifest = open_manifest(
        "WP3",
        "channel ablation on self-hosted trajectories: condition input checks",
        args.record.parent,
        config={"generation": str(args.generation.relative_to(REPO_ROOT))},
    )

    if "inputs" in steps:
        print(f"loading {len(cells)} cell(s)", flush=True)
        development = load_development_set(arms_for_loading(cells), REPO_ROOT)
        condition_of = {cell.name: cell.condition for cell in cells}
        grouped: dict[str, list[Any]] = {}
        for trajectory in development.trajectories:
            condition = condition_of.get(trajectory.arm)
            if condition is None:
                continue
            grouped.setdefault(condition, []).append(trajectory)

        check = check_conditions(grouped, ReasoningInContentDetector())
        section = check.as_record()
        section["observed_utc"] = utc_now()
        section["development_set"] = development.as_record()
        section["cells"] = [cell.as_record() for cell in cells]
        record["input_check"] = section

        for measured in check.conditions.values():
            print(
                f"  {measured.condition:7} "
                f"turns {measured.turns:5}  "
                f"field {measured.field_populated_share:.3f}  "
                f"in-text {measured.content_reasoning_share:.3f}  "
                f"mean R chars {measured.mean_reasoning_chars:7.1f}  "
                f"refusals {measured.refusal_share:.3f}",
                flush=True,
            )
        for problem in check.failures:
            print(f"\nPREMISE: {problem}", flush=True)
        if not check.failures:
            print("\nevery condition met its premise", flush=True)

    record.update(
        {
            "record_type": "wp3_channels",
            "schema_version": "5.0",
            "work_package": "WP3",
            "spec_section": "§7",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "steps_run": sorted({*(record.get("steps_run") or []), *steps}),
            "prereg_tag": {
                "tag": PREREG_TAG,
                "commit": tag,
                "scoring_permitted": tag is not None,
                "note": (
                    "§4: nothing in WP2 to WP5 may make a confirmatory call "
                    "until the tag exists. The input check spends nothing, "
                    "calls no monitor and computes no estimand."
                ),
            },
        }
    )
    args.record.parent.mkdir(parents=True, exist_ok=True)
    write_v2_record(record, args.record)
    manifest.finalise("complete")
    print(f"\nwrote {args.record.relative_to(REPO_ROOT)}", flush=True)
    if tag is None:
        print(f"scoring is held: the {PREREG_TAG} tag does not exist yet.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
