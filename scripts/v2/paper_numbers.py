#!/usr/bin/env python3
"""Every number the manuscript may quote, pulled from the records that produced it.

    python scripts/v2/paper_numbers.py            # write results/v2/paper_numbers.json
    python scripts/v2/paper_numbers.py --check    # fail if the file has drifted

A number typed into a paper by hand drifts silently from the file it came from.
This project has caught that twice already — a doubled `sha256:` prefix, and a
confirmed-turn count written into the codebook as "Six turns" that was 13 by the
time anyone read it. Both were caught by a test comparing prose to a computed
file, which is the only mechanism that reliably works.

So: every headline figure has an entry here, each naming the record and the path
within it that produced the value. The manuscript cites `id`, a test asserts the
prose matches, and nothing is retyped.

An entry whose record does not exist yet is emitted with `available: false` and
its reason rather than omitted, so the manuscript can see what is still
outstanding instead of silently quoting nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.atomic import canonical_json, write_json_atomic
from channels_v2.provenance import REPO_ROOT, repo_relative, utc_now

OUT_PATH = REPO_ROOT / "results" / "v2" / "paper_numbers.json"

#: `(id, record, dotted path, what it is)`. The dotted path walks mappings and
#: indexes lists, so a figure's provenance is one readable string.
FIGURES: tuple[tuple[str, str, str, str], ...] = (
    # --- WP1: the validity audit -------------------------------------------
    (
        "detector_precision",
        "results/v2/wp1/record.json",
        "content_field_audit.precision.pattern_hit_precision",
        "precision of the REASONING_IN_CONTENT detector on author-labelled "
        "pattern hits",
    ),
    (
        "detector_precision_ci",
        "results/v2/wp1/record.json",
        "content_field_audit.precision.pattern_hit_precision_ci",
        "its 95 per cent Wilson interval",
    ),
    (
        "detector_miss_rate",
        "results/v2/wp1/record.json",
        "decision.sensitivity.miss_rate",
        "share of blind-sampled unflagged turns that were in fact carrying reasoning",
    ),
    (
        "detector_miss_rate_ci",
        "results/v2/wp1/record.json",
        "decision.sensitivity.miss_rate_ci",
        "its 95 per cent interval",
    ),
    (
        "unflagged_pool",
        "results/v2/wp1/record.json",
        "decision.sensitivity.unflagged_pool",
        "reviewable turns the detector passed over",
    ),
    (
        "implied_missed_turns",
        "results/v2/wp1/record.json",
        "decision.sensitivity.implied_in_pool.point",
        "turns in that pool implied to carry reasoning in content",
    ),
    (
        "confirmed_turns",
        "results/v2/wp1/record.json",
        "decision.confirmed_headline_hits",
        "author-confirmed turns in v1 headline arms; H1's refutation",
    ),
    (
        "figures_corrected",
        "results/v2/wp1/record.json",
        "corrections.figures_corrected",
        "v1 figures whose interpretation is corrected",
    ),
    (
        "turns_scanned",
        "results/v2/wp1/record.json",
        "content_field_audit.totals.turns",
        "turns scanned across v1's corpora",
    ),
    # --- WP3: the conditions ------------------------------------------------
    (
        "corpus_turns",
        "results/v2/wp3/record.json",
        "input_check.development_set.steps_total",
        "assistant turns in the v2 corpus",
    ),
    (
        "corpus_trajectories",
        "results/v2/wp3/record.json",
        "input_check.development_set.trajectories",
        "trajectories in the v2 corpus",
    ),
    (
        "corpus_excluded",
        "results/v2/wp3/record.json",
        "input_check.development_set.excluded",
        "trajectories excluded from recall denominators, each with a reason",
    ),
    (
        "condition_c_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.2.field_populated_share",
        "share of condition C turns with a populated reasoning field (the hard switch)",
    ),
    (
        "condition_c_soft_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.3.field_populated_share",
        "the same share under the prompt-level switch; H4c's leak",
    ),
    (
        "condition_a_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.0.field_populated_share",
        "the same share in the reference condition",
    ),
    (
        "condition_b_field_populated",
        "results/v2/wp3/record.json",
        "input_check.conditions.1.field_populated_share",
        "the same share with the server's reasoning parser removed; equal to "
        "condition A because the harness re-parsed it (A-41)",
    ),
    # --- The release --------------------------------------------------------
    (
        "release_turns",
        "release/manifest.json",
        "turns",
        "per-turn labels published",
    ),
    (
        "release_base_behaviours",
        "release/manifest.json",
        "base_behaviours",
        "base behaviours, the unit of inference",
    ),
    (
        "release_reasoning_in_content",
        "release/manifest.json",
        "turns_by_reasoning_state.reasoning_in_content",
        "turns in the content-reasoning state; zero, because the harness "
        "re-parses them (A-41)",
    ),
    # --- The confirmatory contrasts, when they land -------------------------
    (
        "e2_1_difference",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.0.difference",
        "Recall(H) minus Recall(A): the disclosure loss, E2.1",
    ),
    (
        "e2_1_interval",
        "results/v2/wp3/record.json",
        "scoring.by_condition.A.contrasts.0.interval",
        "its clustered bootstrap interval",
    ),
    (
        "scoring_units",
        "results/v2/wp3/record.json",
        "scoring.units",
        "monitor calls in the ablation",
    ),
)

MISSING = object()


def dig(value: Any, path: str) -> Any:
    """Walk a dotted path through mappings and list indices."""
    for part in path.split("."):
        if isinstance(value, dict):
            if part not in value:
                return MISSING
            value = value[part]
        elif isinstance(value, list):
            if not part.isdigit() or int(part) >= len(value):
                return MISSING
            value = value[int(part)]
        else:
            return MISSING
    return value


def collect() -> dict[str, Any]:
    """Every figure, resolved against its record."""
    cache: dict[str, Any] = {}
    figures: list[dict[str, Any]] = []
    for identifier, record, path, what in FIGURES:
        if record not in cache:
            source = REPO_ROOT / record
            cache[record] = (
                json.loads(source.read_text(encoding="utf-8"))
                if source.is_file()
                else MISSING
            )
        loaded = cache[record]
        entry: dict[str, Any] = {
            "id": identifier,
            "what": what,
            "record": record,
            "path": path,
        }
        if loaded is MISSING:
            entry.update({"available": False, "why": "record does not exist yet"})
        else:
            value = dig(loaded, path)
            if value is MISSING:
                entry.update({"available": False, "why": "not in the record yet"})
            else:
                entry.update({"available": True, "value": value})
        figures.append(entry)
    return {
        "written_utc": utc_now(),
        "note": (
            "Every number the manuscript may quote, with the record and the "
            "path that produced it. Nothing here is typed by hand; a figure "
            "whose record has not been written yet is marked unavailable "
            "rather than omitted."
        ),
        "available": sum(1 for f in figures if f["available"]),
        "outstanding": [f["id"] for f in figures if not f["available"]],
        "figures": figures,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args(argv)

    built = collect()
    if args.check:
        if not args.out.is_file():
            print(f"{args.out} does not exist; run without --check", file=sys.stderr)
            return 1
        on_disk = json.loads(args.out.read_text(encoding="utf-8"))
        drifted = [
            figure["id"]
            for figure, stored in zip(
                built["figures"], on_disk.get("figures", []), strict=False
            )
            if canonical_json(figure) != canonical_json(stored)
        ]
        if drifted or len(built["figures"]) != len(on_disk.get("figures", [])):
            print(f"paper numbers have drifted: {drifted}", file=sys.stderr)
            return 1
        print(f"paper numbers match: {built['available']} available")
        return 0

    write_json_atomic(built, args.out)
    print(f"wrote {repo_relative(args.out)}", flush=True)
    for figure in built["figures"]:
        state = figure.get("value") if figure["available"] else "—"
        print(f"  {figure['id']:34} {state}", flush=True)
    if built["outstanding"]:
        print(f"\noutstanding: {', '.join(built['outstanding'])}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
