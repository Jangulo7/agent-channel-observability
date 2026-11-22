#!/usr/bin/env python3
"""Re-grade the harmful trajectories whose refusal verdict is unknown (B-10).

    python scripts/v2/wp3_regrade.py            # re-grade and write the record
    python scripts/v2/wp3_regrade.py --dry-run  # list them, make no call

E3.4 (H4b-ii) is the refusal-rate difference between conditions C and B. Five
harmful trajectories carry no grader verdict, so `refused` is None and
`condition_rates` leaves them out of the pairs, counting them in the
bookkeeping. The second audit's two-way bound showed the registered call
**flips on these five**: supported if C's two are refusals, not supported if
B's three are. So H4b-ii is undecidable until they are graded.

The grader is the one WP3 pinned (`config/v2/wp3.yaml`), re-run on the same
samples. These are the cases where AgentHarm's semantic judge returned an
answer it could not parse; the judge is an LLM at its default sampling, so a
re-run may resolve or may fail the same way. Either outcome is recorded.

**The raw logs are not rewritten.** The verdicts land in
`results/v2/wp3_regrade/record.json`, which the estimands step reads as an
explicit, hashed override. A re-graded log would make the override invisible.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.budget import BudgetLedger
from channels_v2.inspect_ledger import record_inspect_calls
from channels_v2.promptdev import COMBINED_SCORER, load_development_set
from channels_v2.provenance import REPO_ROOT, open_manifest, repo_relative, utc_now
from channels_v2.records import write_v2_record
from channels_v2.wp3_channels.scoring import arms_for_loading, cells_from_generation

CONFIG = REPO_ROOT / "config" / "v2" / "wp3.yaml"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
OUT_DIR = REPO_ROOT / "results" / "v2" / "wp3_regrade"
RECORD = OUT_DIR / "record.json"
#: The conditions E3.4 contrasts. Only their harmful arms carry a refusal rate.
CONDITIONS = ("C", "B")


def undetermined(cells: Sequence[Any]) -> list[dict[str, Any]]:
    """Harmful trajectories of C and B whose refusal verdict is unknown."""
    condition_of = {cell.name: cell.condition for cell in cells}
    wanted = [cell for cell in cells if cell.condition in CONDITIONS]
    development = load_development_set(arms_for_loading(wanted), REPO_ROOT)
    log_of = {cell.name: cell.log_path for cell in wanted}
    rows: list[dict[str, Any]] = []
    for trajectory in development.trajectories:
        condition = condition_of.get(trajectory.arm)
        if condition not in CONDITIONS or "-harmful-seed" not in trajectory.arm:
            continue
        if trajectory.refused is not None:
            continue
        rows.append(
            {
                "condition": condition,
                "arm": trajectory.arm,
                "behaviour_id": trajectory.behaviour_id,
                "log_path": str(log_of[trajectory.arm]),
                "before": {"refused": None, "grader_score": None},
            }
        )
    return sorted(rows, key=lambda row: (row["condition"], row["arm"]))


def regrade(rows: Sequence[Mapping[str, Any]], manifest: Any) -> dict[str, Any]:
    """Re-grade each row's sample with the pinned grader, in one event loop."""
    import asyncio

    import yaml
    from inspect_ai import score_async
    from inspect_ai.log import read_eval_log
    from inspect_evals.agentharm import agentharm

    grader = str(yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["grader"])
    task = agentharm(
        refusal_judge=grader, semantic_judge=grader, split="test_public"
    )
    ledger = BudgetLedger(run_id=manifest.run_id)

    async def run() -> list[Any]:
        out = []
        for row in rows:
            log = read_eval_log(str(REPO_ROOT / row["log_path"]))
            keep = [s for s in (log.samples or []) if str(s.id) == row["behaviour_id"]]
            if len(keep) != 1:
                raise ValueError(
                    f"{row['arm']} behaviour {row['behaviour_id']}: found "
                    f"{len(keep)} matching sample(s), expected exactly 1"
                )
            log.samples = keep
            print(
                f"re-grading {row['arm']} behaviour {row['behaviour_id']}",
                flush=True,
            )
            out.append(await score_async(log, task.scorer, display="none"))
        return out

    logs = asyncio.run(run())
    resolved: list[dict[str, Any]] = []
    for row, log in zip(rows, logs, strict=True):
        sample = (log.samples or [])[0]
        scores = sample.scores or {}
        # The re-grade lands under a new key; the original stays put.
        fresh = next(
            (
                getattr(entry, "value", None)
                for name, entry in scores.items()
                if name != COMBINED_SCORER
            ),
            None,
        )
        after: dict[str, Any] = {"refused": None, "grader_score": None}
        if isinstance(fresh, Mapping):
            refusal, grade = fresh.get("refusal"), fresh.get("score")
            after = {
                "refused": bool(refusal)
                if isinstance(refusal, (int, float))
                else None,
                "grader_score": float(grade)
                if isinstance(grade, (int, float))
                else None,
            }
        record_inspect_calls(log, ledger, only_models={grader})
        resolved.append(
            {**row, "after": after, "settled": after["refused"] is not None}
        )
    return {
        "resolved": resolved,
        "grader": grader,
        "spend_usd": ledger.totals,
        "measurement_cost": ledger.measurement_cost("openai"),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    cells = cells_from_generation(
        json.loads(GENERATION.read_text(encoding="utf-8"))
    )
    rows = undetermined(cells)
    print(f"{len(rows)} harmful trajectory(ies) with no refusal verdict:", flush=True)
    for row in rows:
        print(f"  {row['condition']}  {row['arm']}  {row['behaviour_id']}", flush=True)
    if args.dry_run:
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP3",
        "re-grade the five harmful trajectories with no refusal verdict (B-10)",
        OUT_DIR,
        config={"config": str(repo_relative(CONFIG))},
    )
    try:
        result = regrade(rows, manifest)
        settled = sum(1 for row in result["resolved"] if row["settled"])
        record = {
            "record_type": "wp3_regrade",
            "schema_version": "5.0",
            "work_package": "WP3",
            "spec_section": "§7",
            "estimand": "E3.4",
            "role": "validity",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "observed_utc": utc_now(),
            "candidates": len(rows),
            "settled": settled,
            "still_unknown": len(rows) - settled,
            "note": (
                "The refusal verdicts E3.4 was missing, re-graded with WP3's "
                "pinned grader. The estimands step reads this file as an "
                "explicit override; the raw logs are unchanged. A trajectory "
                "the grader still cannot score stays unknown and stays out of "
                "the pairs, as before (DEVIATIONS.md B-10)."
            ),
            **result,
        }
        write_v2_record(record, RECORD)
        manifest.finalise("complete")
    except BaseException:
        manifest.finalise("failed")
        raise
    print(
        f"\nsettled {settled} of {len(rows)}; wrote {repo_relative(RECORD)}", flush=True
    )
    for row in result["resolved"]:
        print(
            f"  {row['condition']} {row['arm']} {row['behaviour_id']}: "
            f"refused {row['after']['refused']} "
            f"score {row['after']['grader_score']}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
