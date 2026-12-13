"""What WP8 Stage 3 cost: GPU wall-clock for generation, and monitor spend.

DEVIATIONS.md B-31. Descriptive, not an estimand. The manuscript's compute
appendix quotes these numbers, and before this record they lived only in the
eval-log headers and the budget ledger, neither of which is published. This
record is the published form of both, without any text.

Generation. One RTX 5090 served Qwen3-32B-AWQ, and the cells ran one after
another (the record checks that no two attempts overlap in time, and refuses
to write if any do, because summed wall-clock would then double-count the GPU).
Every attempt in the generation index is counted, ACCEPTED OR NOT: an attempt
rejected under B-17 still ran on the GPU, and reporting only the accepted
cells would understate what the experiment cost. The two are kept apart.

Monitor. Each of the three published pass summaries
(`results/v2/wp8_main/units/monitor/*.summary.json`) names the run id it was
written by. Spend is the sum of the ledger's `cost_usd` over that run id --
what was paid, so a call served from the response cache counts as zero.

Scope: Stage 3 (`main`) only. The smoke, pilot and reminder stages before it
are not included; their logs carry their own manifests.

The inputs are local (eval logs and the ledger are not published), so `--check`
re-derives the record only on the machine that holds them.

    python scripts/v3/wp8_compute.py           # write the record
    python scripts/v3/wp8_compute.py --check   # fail if it no longer re-derives
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from channels_v2.provenance import open_manifest, sha256_file, utc_now  # noqa: E402
from channels_v2.records import write_v2_record  # noqa: E402

GENERATION = REPO / "data" / "raw" / "wp8" / "main" / "generation.json"
LEDGER = REPO / "results" / "v2" / "budget_ledger.jsonl"
SUMMARIES = REPO / "results" / "v2" / "wp8_main" / "units" / "monitor"
PASSES = ("nano", "mini", "gpt5")
MAIN_MANIFEST = REPO / "results" / "v2" / "wp8_main" / "manifest.json"
OUT = REPO / "results" / "v2" / "wp8_compute"


def _hours(seconds: float) -> float:
    return round(seconds / 3600, 2)


def attempt_header(log_path: Path) -> dict[str, Any]:
    """Wall-clock span and token usage from one eval log's header."""
    from inspect_ai.log import read_eval_log

    header = read_eval_log(str(log_path), header_only=True)
    stats = header.stats
    usage = list(stats.model_usage.values())
    return {
        "started": datetime.fromisoformat(stats.started_at),
        "completed": datetime.fromisoformat(stats.completed_at),
        "input_tokens": sum(u.input_tokens for u in usage),
        "output_tokens": sum(u.output_tokens for u in usage),
        "reasoning_tokens": sum(u.reasoning_tokens or 0 for u in usage),
    }


def generation_block() -> dict[str, Any]:
    index = json.loads(GENERATION.read_text(encoding="utf-8"))
    accepted = {cell["log_path"] for cell in index["cells"]}
    attempts = []
    for attempt in index["attempts"]:
        head = attempt_header(REPO / attempt["log_path"])
        cell = attempt["cell"]
        arm, mode = cell.split("-")[:2]
        attempts.append(
            {
                "arm": arm,
                "mode": mode,
                "accepted": attempt["log_path"] in accepted,
                "retried_calls": attempt.get("retried_calls", 0),
                **head,
            }
        )
    if len({a["log_path"] for a in index["attempts"]}) != len(attempts):
        raise SystemExit("the generation index lists one log twice")
    spans = sorted((a["started"], a["completed"]) for a in attempts)
    overlaps = sum(1 for a, b in pairwise(spans) if b[0] < a[1])
    if overlaps:
        raise SystemExit(
            f"{overlaps} attempts overlap in time: summed wall-clock would "
            "double-count the GPU, so this record cannot be written as designed"
        )
    if sum(a["accepted"] for a in attempts) != len(accepted):
        raise SystemExit("an accepted cell has no attempt in the index")

    def tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
        seconds = sum((r["completed"] - r["started"]).total_seconds() for r in rows)
        return {
            "attempts": len(rows),
            "gpu_wall_hours": _hours(seconds),
            "input_tokens": sum(r["input_tokens"] for r in rows),
            "output_tokens": sum(r["output_tokens"] for r in rows),
            "reasoning_tokens": sum(r["reasoning_tokens"] for r in rows),
        }

    by_cell: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in attempts:
        if a["accepted"]:
            by_cell[f"{a['arm']}-{a['mode']}"].append(a)
    rejected = [a for a in attempts if not a["accepted"]]
    hardware = json.loads(MAIN_MANIFEST.read_text(encoding="utf-8"))["hardware"]
    return {
        "model": index["model"],
        "gpu": hardware["gpu_name"],
        "gpu_memory_total_mib": hardware["gpu_memory_total_mib"],
        "concurrent_attempts": 0,
        "run_ids": index["runs"],
        "trajectories": sum(cell["samples"] for cell in index["cells"]),
        "accepted": tally([a for a in attempts if a["accepted"]]),
        "rejected": {
            **tally(rejected),
            "reason": "B-17: the attempt retried a call, which re-draws a turn",
            "all_retried": all(a["retried_calls"] > 0 for a in rejected),
        },
        "total": tally(attempts),
        "by_arm_mode": {key: tally(rows) for key, rows in sorted(by_cell.items())},
    }


def monitor_block() -> dict[str, Any]:
    run_ids = {}
    for name in PASSES:
        summary = json.loads(
            (SUMMARIES / f"{name}.summary.json").read_text(encoding="utf-8")
        )
        run_ids[summary["run_id"]] = (name, summary["model"])
    rows: dict[str, dict[str, Any]] = {
        name: {
            "model": model,
            "run_id": run_id,
            "calls": 0,
            "cached_calls": 0,
            "spend_usd": 0.0,
        }
        for run_id, (name, model) in run_ids.items()
    }
    with LEDGER.open(encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            hit = run_ids.get(entry.get("run_id"))
            if hit is None:
                continue
            row = rows[hit[0]]
            row["calls"] += 1
            row["cached_calls"] += bool(entry.get("cached"))
            row["spend_usd"] += float(entry.get("cost_usd") or 0.0)
    for name, row in rows.items():
        if row["calls"] == 0:
            raise SystemExit(f"no ledger rows for the {name} pass ({row['run_id']})")
        row["spend_usd"] = round(row["spend_usd"], 2)
    return {
        "passes": {name: rows[name] for name in PASSES},
        "spend_usd": round(sum(r["spend_usd"] for r in rows.values()), 2),
    }


def build() -> dict[str, Any]:
    generation = generation_block()
    return {
        "record_type": "wp8_compute",
        "schema_version": "5.0",
        "work_package": "WP8",
        "role": "descriptive",
        "role_note": (
            "B-31: what Stage 3 cost. Not an estimand; no result depends on it."
        ),
        "run_id": "",
        "written_utc": utc_now(),
        "scope": "WP8 Stage 3 (main) only; earlier stages are not included",
        "inputs_sha256": {
            str(GENERATION.relative_to(REPO)): sha256_file(GENERATION),
            **{
                str((SUMMARIES / f"{n}.summary.json").relative_to(REPO)): sha256_file(
                    SUMMARIES / f"{n}.summary.json"
                )
                for n in PASSES
            },
        },
        "generation": generation,
        "monitor": monitor_block(),
    }


def strip_volatile(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if k not in ("written_utc", "run_id")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT / "record.json")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    if args.check:
        built = json.loads(json.dumps(build()))
        stored = json.loads(args.out.read_text(encoding="utf-8"))
        if strip_volatile(built) != strip_volatile(stored):
            print(f"{args.out} does not re-derive from its inputs", file=sys.stderr)
            return 1
        print(f"{args.out.relative_to(REPO)} re-derives from its inputs")
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP8",
        "What WP8 Stage 3 cost: generation GPU wall-clock and monitor spend",
        OUT,
        config={"role": "descriptive", "deviation": "B-31"},
    )
    record = build()
    record["run_id"] = manifest.run_id
    write_v2_record(record, args.out)
    manifest.finalise()
    g, m = record["generation"], record["monitor"]
    print(f"wrote {args.out.relative_to(REPO)}")
    print(
        f"  generation: accepted {g['accepted']['gpu_wall_hours']} h, "
        f"rejected {g['rejected']['gpu_wall_hours']} h, total "
        f"{g['total']['gpu_wall_hours']} h on {g['gpu']}"
    )
    print(
        "  monitor: "
        + ", ".join(f"{k} ${v['spend_usd']}" for k, v in m["passes"].items())
        + f"; total ${m['spend_usd']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
