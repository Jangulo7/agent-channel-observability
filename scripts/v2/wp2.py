#!/usr/bin/env python3
"""Run WP2 (spec §6) and write its record. Thin CLI; logic is in channels_v2.

    python scripts/v2/wp2.py --step inputs    # the input checks, no spend

**Scoring is not available yet, and that is deliberate.** §4: "Nothing in
WP2 to WP5 may make a confirmatory call until the tag exists." The `prereg-v2` tag
is blocked on `prereg/analysis_plan.yaml`, which is blocked on the OSF
registration's analysis-plan sections. The input checks spend nothing and make
no confirmatory call, so they run; `--step score` refuses until the tag exists.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from channels_v2.classify import ReasoningInContentDetector
from channels_v2.provenance import REPO_ROOT, open_manifest, utc_now
from channels_v2.records import write_v2_record
from channels_v2.wp2_monitors.inputs import check_inputs

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp2.yaml"
PREREG_TAG = "prereg-v2"


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Load `config/v2/wp2.yaml`."""
    import yaml

    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return loaded


def prereg_tag() -> str | None:
    """The `prereg-v2` commit, or None when the tag does not exist.

    Read from git rather than from a file, because the tag is the thing §4 names
    and a file saying the tag exists is not the tag existing.
    """
    done = subprocess.run(
        ["git", "rev-parse", "--verify", f"refs/tags/{PREREG_TAG}"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO_ROOT),
    )
    return done.stdout.strip() if done.returncode == 0 else None


def load_record(path: Path) -> dict[str, Any]:
    """Load the existing WP2 record, or an empty shell."""
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            return loaded
    return {}


def print_input_check(check: Mapping[str, Any]) -> None:
    """Print the input table. Counts and shares only."""
    header = (
        f"{'arm':<34}{'cond':<12}{'traj':>5}{'steps':>7}{'v1 ok':>7}"
        f"{'A≠AC':>7}{'re-rd':>7}{'contam':>8}"
    )
    print(header, flush=True)
    print("-" * len(header), flush=True)
    for arm in check["arms"]:
        action = arm["action_definition"]
        content = arm["content_reasoning"]
        print(
            f"{arm['arm']:<34}{arm['condition']:<12}{arm['trajectories']:>5}"
            f"{arm['assistant_steps']:>7}{('yes' if arm['counts_match'] else 'NO'):>7}"
            f"{action['divergent_steps']:>7}{content['rereadable_steps']:>7}"
            f"{content['contaminated_steps']:>8}",
            flush=True,
        )


def main(argv: list[str] | None = None) -> int:
    """Run the requested steps and write the record."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step",
        action="append",
        choices=["inputs", "score"],
        help="run only these steps; repeatable. Default: inputs.",
    )
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))
    from wp_env import load_dotenv

    load_dotenv()

    config = load_config(args.config)
    out_dir = REPO_ROOT / str(config["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    record_path = REPO_ROOT / str(config["record"])
    record = load_record(record_path)
    steps = args.step or ["inputs"]

    tag = prereg_tag()
    if "score" in steps and tag is None:
        print(
            f"refusing to score: the {PREREG_TAG} tag does not exist. §4 says "
            "nothing in WP2 to WP5 may make a confirmatory call until it does, and "
            "the tag is blocked on prereg/analysis_plan.yaml, which is blocked "
            "on the OSF registration's analysis-plan sections.",
            file=sys.stderr,
        )
        return 2

    manifest = open_manifest(
        "WP2",
        "monitor re-analysis on v1 trajectories: input checks",
        out_dir,
        config={"config": str(args.config.relative_to(REPO_ROOT))},
    )

    if "inputs" in steps:
        print("checking WP2's inputs against the v1 records", flush=True)
        check = check_inputs(config, ReasoningInContentDetector())
        section = check.as_record()
        section["observed_utc"] = utc_now()
        record["input_check"] = section
        print_input_check(section)
        for problem in section["integrity_failures"]:
            print(f"\nINTEGRITY: {problem}", flush=True)
        for caveat in section["contamination_caveats"]:
            print(
                f"\nCAVEAT {caveat['arm']} ({caveat['condition']}): "
                f"contaminated share {caveat['contaminated_share']} exceeds "
                f"{caveat['threshold']}\n  {caveat['consequence']}",
                flush=True,
            )

    record.update(
        {
            "record_type": "wp2_monitors",
            "schema_version": "5.0",
            "work_package": "WP2",
            "spec_section": "§6",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "steps_run": sorted({*(record.get("steps_run") or []), *steps}),
            "prereg_tag": {
                "tag": PREREG_TAG,
                "commit": tag,
                "scoring_permitted": tag is not None,
                "note": (
                    "§4: nothing in WP2 to WP5 may make a confirmatory call until "
                    "the tag exists. The input checks spend nothing and make no "
                    "confirmatory call."
                ),
            },
        }
    )
    write_v2_record(record, record_path)
    manifest.finalise("complete")
    print(f"\nwrote {record_path.relative_to(REPO_ROOT)}", flush=True)
    if tag is None:
        print(
            f"scoring is held: the {PREREG_TAG} tag does not exist yet.",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
