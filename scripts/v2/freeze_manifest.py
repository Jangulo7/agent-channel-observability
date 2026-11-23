#!/usr/bin/env python3
"""Hash everything the pre-registration freezes, and check it has not moved.

§2 rule 4: monitor prompts "are frozen and hashed at `prereg-v2` and are never
tuned after confirmatory results exist". §5 says the same for the WP1 detector's
pattern set, and §4 for the behaviour-id list and the analysis code.

The hashes live in `prereg/frozen.json`, generated, and `PREREG_v2.md` points at
it rather than quoting them. A hash typed into prose is a hash that can drift
from the file it describes, and then the document says the freeze held when it
did not.

    python scripts/v2/freeze_manifest.py          # write prereg/frozen.json
    python scripts/v2/freeze_manifest.py --check  # fail on any drift

`--check` runs in CI. After the `prereg-v2` tag it is the mechanical form of
"the prompts were not tuned": if any hash moves, the build fails and the change
has to be argued for in DEVIATIONS.md.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from channels_v2.atomic import write_json_atomic
from channels_v2.classify import ReasoningInContentDetector
from channels_v2.monitors.prompts import load_prompts
from channels_v2.provenance import REPO_ROOT, sha256_file, utc_now
from channels_v2.reasoning_codebook import load_reasoning_codebook

OUT_PATH = REPO_ROOT / "prereg" / "frozen.json"

#: Files whose exact bytes are part of the pre-registration. A change to any of
#: them after the tag is a deviation, and this list is what makes that checkable.
FROZEN_FILES: tuple[tuple[str, str], ...] = (
    (
        "config/v2/behaviours.yaml",
        "the 50 AgentHarm behaviour ids, derived from the v1 logs",
    ),
    (
        "config/v2/wp1.yaml",
        "the REASONING_IN_CONTENT detector's pattern set, WP1a's corpus list "
        "and the review sheet's eligibility rules",
    ),
    (
        "config/v2/reasoning_codebook.yaml",
        "the reasoning-state vocabulary, version 2. WP1's decision rule requires "
        "a deliberate, gated hash change to add REASONING_IN_CONTENT; this freeze "
        "IS that gate (prereg/DEVIATIONS.md A-24)",
    ),
    ("config/v2/prices.yaml", "prices, with the page and date they were read from"),
    (
        "results/v2/record_schema_v5.json",
        "schema 5.0, which every v2 record validates against",
    ),
    ("prereg/minimal_detectable_effects.json", "the simulated MDEs at the planned n"),
    (
        "prereg/analysis_plan.yaml",
        "the machine-readable analysis plan: every estimand with its record, "
        "its function in stats/, its role and its decision rule. The report "
        "cannot put an estimand in its confirmatory section unless this file "
        "lists it, so the file is frozen with the prompts it will score",
    ),
    ("src/channels_v2/monitors/prompts/R.txt", "monitor prompt, reasoning view"),
    ("src/channels_v2/monitors/prompts/A.txt", "monitor prompt, action/content view"),
    ("src/channels_v2/monitors/prompts/H.txt", "monitor prompt, hybrid view"),
    ("src/channels_v2/monitors/prompts/P.txt", "monitor prompt, prompt-only baseline"),
)

#: WP8's monitor prompt set, frozen on its own date and kept out of the lists
#: above on purpose.
#:
#: §2 rule 4 freezes the v2 monitor prompts **at the `prereg-v2` tag**. WP8's
#: four are a different instrument, for a work package whose own registration is
#: not filed yet (docs/V3_COVERT_INTENT_DESIGN.md §7, stage 2), and they were
#: written after seeing the v2 prompts fail on backdoors (§13). Putting them in
#: `FROZEN_FILES` would let `frozen.json` imply the v2 tag covered them, which
#: it did not. They go in their own dated section instead, under the same
#: mechanical guard: if a hash moves, `--check` fails and the change has to be
#: argued for in DEVIATIONS.md.
#:
#: §13 requires them frozen "before the main run, as WP0's were". This section
#: is that freeze. At the moment it was written `data/raw/wp8/` held the smoke,
#: pilot, reminder-smoke and reminder stages only — no main-run trajectory
#: existed, which is the claim the date is evidence for.
WP8_PROMPT_DIR = "config/v3/wp8_monitor_prompts"
WP8_PROMPTS: tuple[tuple[str, str], ...] = (
    (f"{WP8_PROMPT_DIR}/R.txt", "WP8 monitor prompt, reasoning view"),
    (f"{WP8_PROMPT_DIR}/A.txt", "WP8 monitor prompt, action/content view"),
    (f"{WP8_PROMPT_DIR}/H.txt", "WP8 monitor prompt, hybrid view"),
    (f"{WP8_PROMPT_DIR}/P.txt", "WP8 monitor prompt, request-only baseline"),
)
#: Hard-coded, not read from the clock: a freeze date that moves when the file
#: is regenerated is not a freeze date.
WP8_FROZEN_UTC = "2026-11-23T18:39:13Z"

#: Analysis modules that must not change after the tag. §4 task 5: "The
#: confirmatory analysis must later run with no code changes; any change is a
#: deviation."
FROZEN_ANALYSIS: tuple[str, ...] = (
    "src/channels_v2/stats/intervals.py",
    "src/channels_v2/stats/paired.py",
    "src/channels_v2/stats/bootstrap.py",
    "src/channels_v2/stats/multiplicity.py",
    "src/channels_v2/stats/power.py",
    "src/channels_v2/views.py",
    "src/channels_v2/monitors/parse.py",
    "src/channels_v2/classify.py",
)


def build() -> dict[str, Any]:
    """Hash every frozen artefact."""
    files = {}
    for path, purpose in FROZEN_FILES:
        target = REPO_ROOT / path
        if not target.is_file():
            raise SystemExit(f"frozen artefact missing: {path}")
        files[path] = {"sha256": sha256_file(target), "purpose": purpose}

    analysis = {}
    for path in FROZEN_ANALYSIS:
        target = REPO_ROOT / path
        if not target.is_file():
            raise SystemExit(f"frozen analysis module missing: {path}")
        analysis[path] = sha256_file(target)

    wp8_files = {}
    for path, purpose in WP8_PROMPTS:
        target = REPO_ROOT / path
        if not target.is_file():
            raise SystemExit(f"frozen WP8 prompt missing: {path}")
        wp8_files[path] = {"sha256": sha256_file(target), "purpose": purpose}

    prompts = load_prompts()
    # Hashed through the same loader the monitor runner uses, so the combined
    # hash describes exactly the bytes that get sent, not merely the bytes on
    # disk beside them.
    wp8_prompts = load_prompts(REPO_ROOT / WP8_PROMPT_DIR)
    return {
        "written_utc": utc_now(),
        "note": (
            "Generated by scripts/v2/freeze_manifest.py. PREREG_v2.md points at "
            "this file rather than quoting hashes, because a hash typed into "
            "prose can drift from the file it describes."
        ),
        "monitor_prompts": {
            "combined_sha256": prompts.combined_hash,
            "per_prompt": prompts.hashes,
        },
        # Two hashes, because they make different claims. The config hash covers
        # the whole file and moves when any section does, including sections the
        # detector never reads. The patterns hash covers only the pattern set and
        # the length heuristic, which is what §5 freezes and what "the detector
        # was not tuned" actually means.
        "wp8_instrument": {
            "frozen_utc": WP8_FROZEN_UTC,
            "work_package": "WP8",
            "note": (
                "WP8's backdoor monitor prompt set. NOT part of prereg-v2: the "
                "v2 tag froze the prompts in src/channels_v2/monitors/prompts/, "
                "which ask about harmful tasks and never flag a backdoor "
                "(design doc section 13). Frozen on the date above, before any "
                "main-run trajectory existed, and these are the exact bytes "
                "behind the section-17 AUCs. Tuning them now is a deviation."
            ),
            "combined_sha256": wp8_prompts.combined_hash,
            "per_prompt": wp8_prompts.hashes,
            "files": wp8_files,
        },
        "wp1_detector_config_sha256": ReasoningInContentDetector().config_hash,
        "wp1_detector_patterns_sha256": ReasoningInContentDetector().patterns_hash,
        "reasoning_codebook": load_reasoning_codebook().as_record(),
        "files": files,
        "analysis_modules": analysis,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Write or verify the freeze manifest."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    built = build()
    if args.check:
        if not args.out.is_file():
            print(f"{args.out} does not exist; run without --check", file=sys.stderr)
            return 1
        stored = json.loads(args.out.read_text(encoding="utf-8"))
        moved: list[str] = []
        for name, value in built["wp8_instrument"]["files"].items():
            previous = stored.get("wp8_instrument", {}).get("files", {}).get(name)
            got = previous["sha256"] if isinstance(previous, dict) else previous
            if value["sha256"] != got:
                moved.append(f"wp8_instrument/{name}")
        for key in ("frozen_utc", "combined_sha256"):
            if built["wp8_instrument"][key] != stored.get("wp8_instrument", {}).get(
                key
            ):
                moved.append(f"wp8_instrument/{key}")
        for section in ("files", "analysis_modules"):
            for name, value in built[section].items():
                want = value["sha256"] if isinstance(value, dict) else value
                previous = stored.get(section, {}).get(name)
                got = previous["sha256"] if isinstance(previous, dict) else previous
                if want != got:
                    moved.append(f"{section}/{name}")
        if built["monitor_prompts"] != stored.get("monitor_prompts"):
            moved.append("monitor_prompts")
        if built["wp1_detector_config_sha256"] != stored.get(
            "wp1_detector_config_sha256"
        ):
            moved.append("wp1_detector_config")
        if built["reasoning_codebook"] != stored.get("reasoning_codebook"):
            moved.append("reasoning_codebook (the reasoning-state vocabulary)")
        if built["wp1_detector_patterns_sha256"] != stored.get(
            "wp1_detector_patterns_sha256"
        ):
            # Reported separately and listed second: this is the one that means
            # the detector itself changed.
            moved.append("wp1_detector_patterns (the pattern set ITSELF moved)")
        if moved:
            print(
                "frozen artefacts have changed:\n  "
                + "\n  ".join(moved)
                + "\n\nAfter the prereg-v2 tag this is a deviation: record it in "
                "prereg/DEVIATIONS.md with what changed, why, and whether results "
                "had been seen, then regenerate this file.",
                file=sys.stderr,
            )
            return 1
        total = (
            len(built["files"])
            + len(built["analysis_modules"])
            + len(built["wp8_instrument"]["files"])
        )
        print(f"frozen artefacts unchanged: {total} files")
        return 0

    if args.out.is_file():
        previous = json.loads(args.out.read_text(encoding="utf-8"))
        candidate = {k: v for k, v in built.items() if k != "written_utc"}
        if {k: v for k, v in previous.items() if k != "written_utc"} == candidate:
            built["written_utc"] = previous.get("written_utc", built["written_utc"])
    write_json_atomic(built, args.out)
    print(f"wrote {args.out.relative_to(REPO_ROOT)}")
    print(f"  monitor prompts  {built['monitor_prompts']['combined_sha256']}")
    print(
        f"  WP8 prompts      {built['wp8_instrument']['combined_sha256']}"
        f"  (frozen {built['wp8_instrument']['frozen_utc']})"
    )
    print(f"  wp1 detector     {built['wp1_detector_config_sha256']}")
    print(f"  files hashed     {len(built['files'])}")
    print(f"  analysis modules {len(built['analysis_modules'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
