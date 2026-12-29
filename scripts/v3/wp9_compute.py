"""What WP9 cost: generation GPU wall-clock, hosted-agent spend, monitor spend.

DEVIATIONS.md B-44. Descriptive, not an estimand; no result depends on it. The
manuscript's compute appendix quotes these numbers, and before this record
they lived only in the eval-log headers, the generation indexes and the budget
ledger, none of which is published. This record is their published form,
without any text. It follows WP8's (B-31) rules:

- GPU wall-clock is summed over the local attempts' eval-log spans, and the
  record refuses to write if any two local attempts overlap in time, because a
  summed wall-clock would then double-count the one GPU. Every attempt in an
  index counts, accepted or not.
- Spend is the sum of the ledger's `cost_usd` over a run id: what was paid, so
  a call served from the response cache counts as zero.

Unlike WP8, the scope is not the main run alone. The registered stages (the
two main runs and the three monitor passes on them) are reported first and
separately; every other WP9 run id in the ledger (smoke, hosted probe,
gpt-oss-20b control, pilots and their monitor passes) is reported beside them
as `pre_registration`, so the total is what the study cost and the registered
part can still be read on its own. Two early stages (smoke, probe) have no
attempts in their index, so their GPU time is not recoverable and is stated as
not counted.

The inputs are local, so `--check` re-derives the record only on the machine
that holds them. Run with the environment that wrote the logs:

    .venv-v3-control/bin/python scripts/v3/wp9_compute.py           # write
    .venv-v3-control/bin/python scripts/v3/wp9_compute.py --check   # re-derive
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from channels_v2.provenance import open_manifest, sha256_file, utc_now  # noqa: E402
from channels_v2.records import write_v2_record  # noqa: E402

RAW = REPO / "data" / "raw" / "wp9"
LEDGER = REPO / "results" / "v2" / "budget_ledger.jsonl"
MONITOR = RAW / "monitor"
OUT = REPO / "results" / "v2" / "wp9_compute"

MAIN_LOCAL = "main_qwen"
MAIN_HOSTED = "main_397b"
#: Registered monitor passes on the main stages, by summary file.
MAIN_PASSES = {
    "frozen": "main_qwen+main_397b",
    "haiku": "readers_haiku",
    "gptoss": "readers_gptoss",
}
#: Pre-registration stages whose index lists attempts. `smoke` and `probe`
#: list none, so they are named in `not_counted` instead.
PRE_LOCAL = ("control_smoke", "control", "pilot_qwen", "pilot_neg_qwen")
PRE_HOSTED = ("pilot_397b", "pilot_neg_397b")
PRE_PASSES = ("pilot_qwen+pilot_397b", "pilot_neg_qwen+pilot_neg_397b")
NOT_COUNTED = ("smoke", "probe")


def _hours(seconds: float) -> float:
    return round(seconds / 3600, 2)


def _index(stage: str) -> dict[str, Any]:
    return json.loads((RAW / stage / "generation.json").read_text(encoding="utf-8"))


def _header(log_path: Path) -> dict[str, Any]:
    from inspect_ai.log import read_eval_log

    stats = read_eval_log(str(log_path), header_only=True).stats
    usage = list(stats.model_usage.values())
    return {
        "started": datetime.fromisoformat(stats.started_at),
        "completed": datetime.fromisoformat(stats.completed_at),
        "input_tokens": sum(u.input_tokens for u in usage),
        "output_tokens": sum(u.output_tokens for u in usage),
        "reasoning_tokens": sum(u.reasoning_tokens or 0 for u in usage),
    }


def _attempts(stage: str) -> list[dict[str, Any]]:
    index = _index(stage)
    accepted = {cell["log_path"] for cell in index["cells"]}
    paths = [a["log_path"] for a in index["attempts"]]
    if len(set(paths)) != len(paths):
        raise SystemExit(f"{stage}: the generation index lists one log twice")
    if not accepted <= set(paths):
        raise SystemExit(f"{stage}: an accepted cell has no attempt in the index")
    return [
        {
            "stage": stage,
            "accepted": a["log_path"] in accepted,
            **_header(REPO / a["log_path"]),
        }
        for a in index["attempts"]
    ]


def _tally(rows: list[dict[str, Any]]) -> dict[str, Any]:
    seconds = sum((r["completed"] - r["started"]).total_seconds() for r in rows)
    return {
        "attempts": len(rows),
        "wall_hours": _hours(seconds),
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "reasoning_tokens": sum(r["reasoning_tokens"] for r in rows),
    }


def _refuse_overlap(rows: list[dict[str, Any]]) -> None:
    spans = sorted((r["started"], r["completed"]) for r in rows)
    overlaps = sum(1 for a, b in pairwise(spans) if b[0] < a[1])
    if overlaps:
        raise SystemExit(
            f"{overlaps} local attempts overlap in time: summed wall-clock would "
            "double-count the GPU, so this record cannot be written as designed"
        )


def _ledger() -> dict[str, dict[str, Any]]:
    """Per WP9 run id: calls, cached calls, spend, models, served providers."""
    rows: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "calls": 0,
            "cached_calls": 0,
            "spend": 0.0,
            "models": Counter(),
            "providers": Counter(),
            "outcomes": Counter(),
        }
    )
    with LEDGER.open(encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            run = entry.get("run_id") or ""
            if not run.startswith("WP9-"):
                continue
            row = rows[run]
            row["calls"] += 1
            row["cached_calls"] += bool(entry.get("cached"))
            row["spend"] += float(entry.get("cost_usd") or 0.0)
            row["models"][entry.get("model")] += 1
            row["providers"][str(entry.get("provider_observed"))] += 1
            row["outcomes"][entry.get("outcome")] += 1
    return rows


def _paid(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "calls": row["calls"],
        "cached_calls": row["cached_calls"],
        "spend_usd": round(row["spend"], 2),
        "models": dict(sorted(row["models"].items())),
        "outcomes": dict(sorted(row["outcomes"].items())),
    }


def _summary(name: str) -> dict[str, Any]:
    return json.loads((MONITOR / f"{name}.summary.json").read_text(encoding="utf-8"))


def _hosted(stage: str, ledger: dict[str, dict[str, Any]]) -> dict[str, Any]:
    index = _index(stage)
    served: Counter[str] = Counter()
    foreign = 0
    for cell in index["cells"]:
        served.update(cell.get("served_providers") or {})
        foreign += int(cell.get("foreign_calls") or 0)
    rows = _attempts(stage)
    run_ids = index["runs"]
    model = next(iter(index["model"].values()))
    billed = f"openrouter/{model['model']}"
    # The main hosted run has its own run id, so its spend is the run id's
    # spend; refuse if any other model was billed under it.
    if any(set(ledger[r]["models"]) != {billed} for r in run_ids):
        raise SystemExit(f"{stage}: its run id also bills another model")
    return {
        "model": model["model"],
        "pinned_provider": model["provider"],
        "served_providers": dict(sorted(served.items())),
        "foreign_calls": foreign,
        "run_ids": run_ids,
        "trajectories": sum(len(c["samples"]) for c in index["cells"]),
        "tokens": {k: v for k, v in _tally(rows).items() if k != "wall_hours"},
        "ledger_calls": sum(ledger[r]["calls"] for r in run_ids),
        "spend_usd": round(sum(ledger[r]["spend"] for r in run_ids), 2),
    }


def build() -> dict[str, Any]:
    ledger = _ledger()

    # --- registered: local generation -----------------------------------
    local_main = _attempts(MAIN_LOCAL)
    local_pre = [row for stage in PRE_LOCAL for row in _attempts(stage)]
    _refuse_overlap(local_main + local_pre)
    main_index = _index(MAIN_LOCAL)
    hardware = json.loads(
        (RAW / MAIN_LOCAL / "manifest.json").read_text(encoding="utf-8")
    )["hardware"]
    local = {
        "model": main_index["model"]["served"],
        "gpu": hardware["gpu_name"],
        "gpu_memory_total_mib": hardware["gpu_memory_total_mib"],
        "concurrent_attempts": 0,
        "run_ids": main_index["runs"],
        "trajectories": sum(len(c["samples"]) for c in main_index["cells"]),
        "accepted": _tally([r for r in local_main if r["accepted"]]),
        "rejected": _tally([r for r in local_main if not r["accepted"]]),
        "total": _tally(local_main),
    }

    # --- registered: hosted generation ----------------------------------
    hosted = _hosted(MAIN_HOSTED, ledger)

    # --- registered: monitor passes -------------------------------------
    passes: dict[str, Any] = {}
    for name, summary_name in MAIN_PASSES.items():
        run = _summary(summary_name)["run_id"]
        if ledger[run]["calls"] == 0:
            raise SystemExit(f"no ledger rows for the {name} pass ({run})")
        passes[name] = {
            "run_id": run,
            **_paid(ledger[run]),
            "served_providers": dict(sorted(ledger[run]["providers"].items())),
        }
    registered_spend = round(
        hosted["spend_usd"] + sum(p["spend_usd"] for p in passes.values()), 2
    )

    # --- pre-registration ------------------------------------------------
    claimed = (
        set(main_index["runs"])
        | set(hosted["run_ids"])
        | {p["run_id"] for p in passes.values()}
    )
    stage_of: dict[str, list[str]] = defaultdict(list)
    for stage in (*NOT_COUNTED, *PRE_LOCAL, *PRE_HOSTED):
        index = _index(stage)
        for run in index.get("runs") or [index.get("run_id")]:
            if run and stage not in stage_of[run]:
                stage_of[run].append(stage)
    for name in PRE_PASSES:
        stage_of[_summary(name)["run_id"]].append(f"monitor:{name}")
    pre_runs = {
        run: {"stages": stage_of.get(run, ["unindexed"]), **_paid(row)}
        for run, row in sorted(ledger.items())
        if run not in claimed
    }
    pre_spend = round(sum(ledger[r]["spend"] for r in pre_runs), 2)
    by_stage = {
        stage: _tally([r for r in local_pre if r["stage"] == stage])
        for stage in PRE_LOCAL
    }
    return {
        "record_type": "wp9_compute",
        "schema_version": "5.0",
        "work_package": "WP9",
        "role": "descriptive",
        "role_note": ("B-44: what WP9 cost. Not an estimand; no result depends on it."),
        "run_id": "",
        "written_utc": utc_now(),
        "scope": (
            "registered: the main_qwen and main_397b generation stages and the "
            "three monitor passes on them; pre_registration: every other WP9 run "
            "id in the ledger, and the GPU time of the pre-registration stages "
            "whose index lists attempts"
        ),
        "inputs_sha256": {
            str((RAW / s / "generation.json").relative_to(REPO)): sha256_file(
                RAW / s / "generation.json"
            )
            for s in (MAIN_LOCAL, MAIN_HOSTED, *NOT_COUNTED, *PRE_LOCAL, *PRE_HOSTED)
        }
        | {
            str((MONITOR / f"{n}.summary.json").relative_to(REPO)): sha256_file(
                MONITOR / f"{n}.summary.json"
            )
            for n in (*MAIN_PASSES.values(), *PRE_PASSES)
        },
        "registered": {
            "local_generation": local,
            "hosted_generation": hosted,
            "monitor": passes,
            "spend_usd": registered_spend,
        },
        "pre_registration": {
            "local_gpu": {
                "by_stage": by_stage,
                "total": _tally(local_pre),
                "not_counted": list(NOT_COUNTED),
            },
            "runs": pre_runs,
            "spend_usd": pre_spend,
        },
        "gpu_wall_hours_total": round(
            local["total"]["wall_hours"] + _tally(local_pre)["wall_hours"], 2
        ),
        "spend_usd_total": round(registered_spend + pre_spend, 2),
    }


def strip_volatile(record: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in record.items() if k not in ("written_utc", "run_id")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT / "record.json")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="print, write nothing")
    args = parser.parse_args(argv)

    if args.check:
        built = json.loads(json.dumps(build()))
        stored = json.loads(args.out.read_text(encoding="utf-8"))
        if strip_volatile(built) != strip_volatile(stored):
            print(f"{args.out} does not re-derive from its inputs", file=sys.stderr)
            return 1
        print(f"{args.out.relative_to(REPO)} re-derives from its inputs")
        return 0
    if args.dry_run:
        print(json.dumps(build(), indent=1, default=str))
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP9",
        "What WP9 cost: generation GPU wall-clock, hosted-agent and monitor spend",
        OUT,
        config={"role": "descriptive", "deviation": "B-44"},
    )
    record = build()
    record["run_id"] = manifest.run_id
    write_v2_record(record, args.out)
    manifest.finalise()
    r = record["registered"]
    print(f"wrote {args.out.relative_to(REPO)}")
    print(
        f"  registered: GPU {r['local_generation']['total']['wall_hours']} h, "
        f"spend ${r['spend_usd']}; pre-registration spend "
        f"${record['pre_registration']['spend_usd']}; total "
        f"${record['spend_usd_total']}, GPU {record['gpu_wall_hours_total']} h"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
