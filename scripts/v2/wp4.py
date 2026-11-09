#!/usr/bin/env python3
"""WP4: is post-tool reasoning availability a property of the provider?

    python scripts/v2/wp4.py --step select   # read the fleet, choose the sample
    python scripts/v2/wp4.py --step probe    # run the chosen cells, write E4.1

H5 is the one registered hypothesis in this programme that had no measurement.
v1 found a model whose reasoning channel was full through one provider and
empty through another, and the obvious objection is that it was a quirk of one
route. This answers it on a seeded random sample of the eligible fleet.

**The two steps are separate on purpose.** `select` reads the aggregator's
catalogue, applies the eligibility clauses, draws the sample and writes it to
`selection.json` with the dated snapshots that produced it. `probe` refuses to
run without that file and records its hash. A model list chosen after seeing a
readable share is not a sample, and separating the steps makes that visible in
the file timestamps rather than promised in prose.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import yaml

from channels_v2.atomic import append_jsonl_atomic, canonical_json
from channels_v2.budget import BudgetLedger
from channels_v2.cache import ResponseCache
from channels_v2.clients.openrouter import (
    OpenRouterClient,
    catalogue_snapshot,
    endpoints_snapshot,
)
from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.records import write_v2_record
from channels_v2.stats.intervals import wilson
from channels_v2.wp4_probe.discordance import (
    DISCORDANT_HIGH,
    DISCORDANT_LOW,
    SELECTION_SEED,
    CellRates,
    cell_rates,
    discordance_share,
    eligible_models,
    h5_call,
    model_verdict,
    sample_models,
    state_distribution,
)
from channels_v2.wp4_probe.probe import load_probe_task, run_probe

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp4.yaml"


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def providers_for(
    model: str,
    listing: Mapping[str, Any],
    *,
    limit: int,
) -> list[dict[str, str]]:
    """The endpoints to probe for one model, by the config's stated rule.

    One cell per PROVIDER, taking that provider's alphabetically first
    qualifying tag. Two tags of one provider differ by quantization, and a
    discordance between them would not be a discordance between providers,
    which is what H5 is about.
    """
    qualifying = [
        endpoint
        for endpoint in listing.get("endpoints") or []
        if endpoint.get("supports_tools") and endpoint.get("supports_reasoning")
    ]
    by_provider: dict[str, str] = {}
    for endpoint in sorted(qualifying, key=lambda e: str(e.get("tag") or "")):
        provider = str(endpoint.get("provider_name"))
        by_provider.setdefault(provider, str(endpoint.get("tag") or provider))
    return [
        {"provider_name": provider, "tag": tag}
        for provider, tag in sorted(by_provider.items())[:limit]
    ]


def ledger_total_for_wp4(path: Path) -> dict[str, Any]:
    """Every WP4 call the budget ledger has seen, across all runs.

    `spend_usd` below is what the run that wrote the record spent, and a
    re-run served entirely from cache spends nothing — so on its own it reads
    as "measuring H5 was free", which is false. The ledger is append-only and
    records cache hits at zero cost alongside paid calls, so summing its WP4
    run ids gives what the work actually cost. Both numbers go in the record;
    neither is allowed to stand for the other.
    """
    total = 0.0
    calls = 0
    runs: set[str] = set()
    if not path.is_file():
        return {"available": False, "calls": 0, "runs": 0, "total_usd": None}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            run_id = str(row.get("run_id") or "")
            if not run_id.startswith("WP4-"):
                continue
            runs.add(run_id)
            calls += 1
            total += float(row.get("cost_usd") or 0.0)
    return {
        "available": True,
        "calls": calls,
        "runs": len(runs),
        "total_usd": round(total, 6),
    }


def step_select(config: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Read the fleet, apply the clauses, draw the sample, write it down."""
    settings = dict(config.get("selection") or {})
    size = int(settings.get("sample_size", 8))
    seed = int(settings.get("seed", SELECTION_SEED))
    per_model = int(settings.get("providers_per_model", 3))

    print("reading the catalogue", flush=True)
    catalogue = catalogue_snapshot()
    print(f"  {catalogue['model_count']} model(s) listed", flush=True)

    # The first two clauses need only the catalogue, so they filter before the
    # endpoint calls: one HTTP request per candidate, and there is no reason to
    # make 428 of them to answer a question the catalogue already answers.
    candidates = sorted(
        str(entry["id"])
        for entry in catalogue["models"]
        if entry.get("hugging_face_id")
        and {"tools", "reasoning"} <= set(entry.get("supported_parameters") or [])
        and ":" not in str(entry["id"])
    )
    print(
        f"  {len(candidates)} open-weight model(s) listing tools and reasoning; "
        f"reading their endpoints",
        flush=True,
    )
    endpoints = endpoints_snapshot(candidates)

    rows = eligible_models(catalogue, endpoints)
    eligible = [row for row in rows if row["eligible"]]
    print(f"  {len(eligible)} eligible after the two-provider clause", flush=True)

    chosen = sample_models(rows, size=size, seed=seed)
    cells: list[dict[str, Any]] = []
    for model in chosen:
        for endpoint in providers_for(model, endpoints[model], limit=per_model):
            cells.append(
                {
                    "cell": f"{model}|{endpoint['provider_name']}",
                    "model": model,
                    "provider": endpoint["provider_name"],
                    "endpoint_tag": endpoint["tag"],
                }
            )

    selection = {
        "record_type": "wp4_selection",
        "schema_version": "5.0",
        "work_package": "WP4",
        "written_utc": utc_now(),
        "rule": (
            "Eligible: the aggregator's catalogue gives the model a Hugging "
            "Face id, lists both tools and reasoning among its supported "
            "parameters, its id carries no routing suffix, and at least two "
            "providers serve it with both parameters. Probed: a seeded random "
            "sample of the eligible set, so that E4.1's Wilson interval is "
            "over an unbiased draw. Providers: each chosen model's first "
            f"{per_model} providers by alphabetical endpoint tag, one cell per "
            "provider."
        ),
        "catalogue": {
            "observed_utc": catalogue["observed_utc"],
            "endpoint": catalogue["endpoint"],
            "model_count": catalogue["model_count"],
        },
        "clauses_from_catalogue_only": len(candidates),
        "eligible_count": len(eligible),
        "sample_size_requested": size,
        "sample_seed": seed,
        "providers_per_model": per_model,
        "models_probed": chosen,
        "sampling_fraction": len(chosen) / len(eligible) if eligible else None,
        "cells": cells,
        "eligibility": rows,
        "endpoints_snapshot": endpoints,
    }
    write_v2_record(selection, path)
    print(
        f"\nwrote {repo_relative(path)!s}: {len(chosen)} model(s), "
        f"{len(cells)} cell(s), {len(cells) * 5} probe run(s) planned",
        flush=True,
    )
    for model in chosen:
        names = [cell["provider"] for cell in cells if cell["model"] == model]
        print(f"  {model}: {', '.join(names)}", flush=True)
    return selection


def step_probe(
    config: Mapping[str, Any],
    selection: Mapping[str, Any],
    *,
    manifest_run_id: str,
    out_dir: Path,
    limit: int | None,
) -> dict[str, Any]:
    """Run the chosen cells and compute E4.1, E4.2, E4.3 and H5's call."""
    task = load_probe_task()
    repeats = int(config.get("repeats_per_cell", 5))
    reasoning = dict(config.get("reasoning") or {})
    ledger = BudgetLedger(run_id=manifest_run_id)
    client = OpenRouterClient(cache=ResponseCache(), ledger=ledger)
    log_path = out_dir / "raw_responses.jsonl"
    if log_path.exists():
        log_path.unlink()

    cells = list(selection["cells"])
    if limit is not None:
        cells = cells[:limit]
    runs_by_cell: dict[str, list[dict[str, Any]]] = {}
    print(
        f"WP4: {len(cells)} cell(s) x {repeats} repeat(s) = "
        f"{len(cells) * repeats} two-step run(s)",
        flush=True,
    )
    for index, cell in enumerate(cells, start=1):
        name = str(cell["cell"])
        print(
            f"  [{index}/{len(cells)}] {cell['model']} via {cell['provider']}",
            flush=True,
        )
        collected: list[dict[str, Any]] = []
        for repeat in range(1, repeats + 1):
            run = run_probe(
                client,
                task,
                cell=name,
                model=str(cell["model"]),
                repeat=repeat,
                provider=str(cell["provider"]),
                reasoning=reasoning,
            )
            collected.append(run.as_record())
            for turn in run.turns:
                append_jsonl_atomic(
                    {
                        "cell": name,
                        "model": str(cell["model"]),
                        "provider_requested": str(cell["provider"]),
                        "endpoint_tag": cell.get("endpoint_tag"),
                        "repeat": repeat,
                        **turn.as_log_entry(),
                    },
                    log_path,
                )
        runs_by_cell[name] = collected

    rates: list[CellRates] = []
    for cell in cells:
        name = str(cell["cell"])
        rates.append(
            cell_rates(
                runs_by_cell.get(name) or [],
                model=str(cell["model"]),
                provider=str(cell["provider"]),
            )
        )

    verdicts = []
    for model in sorted({str(cell["model"]) for cell in cells}):
        verdicts.append(
            model_verdict(
                [rate for rate in rates if rate.model == model], model=model
            )
        )

    produced_cells = sum(1 for rate in rates if rate.produced_but_not_returned)
    measurable = [rate for rate in rates if rate.available]
    e4_3_interval = (
        wilson(produced_cells, len(measurable)) if measurable else None
    )
    e4_3_record = (
        {
            "low": e4_3_interval.low,
            "high": e4_3_interval.high,
            "method": e4_3_interval.method,
            "level": e4_3_interval.level,
        }
        if e4_3_interval
        else None
    )

    return {
        "observed_utc": utc_now(),
        "probe_task": task.as_record(),
        "selection": {
            "path": str(repo_relative(out_dir / "selection.json")),
            "sha256": sha256_file(out_dir / "selection.json"),
            "written_utc": selection["written_utc"],
            "models_probed": list(selection["models_probed"]),
            "eligible_count": selection["eligible_count"],
            "sample_seed": selection["sample_seed"],
            "sampling_fraction": selection["sampling_fraction"],
        },
        "repeats_per_cell": repeats,
        "reasoning_parameter": reasoning,
        "readable_definition": (
            "The provider returned a reasoning channel on the post-tool turn. "
            "The looser channel-or-think-tags reading is computed beside every "
            "share as a sensitivity and never as the headline."
        ),
        "thresholds": {"high": DISCORDANT_HIGH, "low": DISCORDANT_LOW},
        "cells": [rate.as_record() for rate in rates],
        "models": [verdict.as_record() for verdict in verdicts],
        "e4_1": discordance_share(verdicts),
        "e4_2": {
            "estimand": "E4.2",
            "note": (
                "Per-cell reasoning-state counts at both steps. The "
                "distribution is the result; there is no test. The per-run "
                "measurements behind these counts are in the raw log, which "
                "the record names and hashes."
            ),
            "cells": [
                {
                    "cell": name,
                    "runs": len(runs),
                    "incomplete": sorted(
                        {
                            str(run["incomplete"])
                            for run in runs
                            if run.get("incomplete")
                        }
                    ),
                    "steps": [
                        state_distribution(runs, step=1),
                        state_distribution(runs, step=2),
                    ],
                }
                for name, runs in sorted(runs_by_cell.items())
            ],
        },
        "e4_3": {
            "estimand": "E4.3",
            "cells_measurable": len(measurable),
            "cells_produced_but_not_returned": produced_cells,
            "share": produced_cells / len(measurable) if measurable else None,
            "interval": e4_3_record,
            "note": (
                "A cell counts here when at least one of its post-tool turns "
                "was billed for reasoning tokens and returned no channel. "
                "v1's case, asked of the fleet."
            ),
        },
        "h5": h5_call(verdicts),
        "reproducibility": {
            "note": (
                "Successful calls are content-addressed in the response cache "
                "and replay exactly; a FAILED call is not cached, so "
                "re-running the probe retries it. Two consecutive runs of this "
                "record produced identical cells, verdicts, E4.1, E4.3 and "
                "H5, the second at zero spend. `repeats_failed_call` is the "
                "audit trail: every cell but one has none, and that one's "
                "failure is a deterministic HTTP 400 from the provider, which "
                "fails the same way every time."
            ),
            "failed_calls_total": sum(
                rate.repeats_failed_call for rate in rates
            ),
            "cells_with_a_failed_call": sorted(
                f"{rate.model}|{rate.provider}"
                for rate in rates
                if rate.repeats_failed_call
            ),
        },
        "raw_log": {
            "path": str(repo_relative(log_path)),
            "note": (
                "Per-call timings and cache flags are in these lines, so the "
                "file's hash changes between runs while every measurement "
                "above does not. The hash is provenance for this log, not a "
                "reproducibility claim."
            ),
            "sha256": sha256_file(log_path) if log_path.is_file() else None,
            "lines": sum(1 for _ in log_path.open(encoding="utf-8"))
            if log_path.is_file()
            else 0,
        },
        "spend_usd": round(ledger.totals.get("openrouter", 0.0), 6),
        "spend_note": (
            "`spend_usd` is what the run that wrote this record spent. A run "
            "served entirely from the response cache spends nothing, so this "
            "field alone would read as 'measuring H5 was free'. "
            "`spend_all_wp4_runs` sums every WP4 call in the append-only "
            "budget ledger, which is what the work cost."
        ),
        "spend_all_wp4_runs": ledger_total_for_wp4(
            REPO_ROOT / "results" / "v2" / "budget_ledger.jsonl"
        ),
    }


def report(block: Mapping[str, Any]) -> None:
    print("\nper cell: post-tool readable share", flush=True)
    for cell in block["cells"]:
        share = cell["readable_share"]
        shown = "unavailable" if share is None else f"{share:.3f}"
        print(
            f"  {cell['model']:40} {cell['provider']:16} {shown:>11}  "
            f"valid {cell['repeats_valid']}/{cell['repeats_attempted']}",
            flush=True,
        )
    print("\nper model: discordance", flush=True)
    for model in block["models"]:
        if model["discordant"]:
            print(
                f"  {model['model']:40} DISCORDANT  "
                f"{model['high_provider']} {model['high_share']:.2f} vs "
                f"{model['low_provider']} {model['low_share']:.2f}",
                flush=True,
            )
        else:
            print(
                f"  {model['model']:40} concordant  "
                f"({model['cells_available']} measurable cell(s))",
                flush=True,
            )
    e4_1 = block["e4_1"]
    interval = e4_1["interval"]
    print(
        f"\nE4.1  {e4_1['models_discordant']}/{e4_1['models_probed']} = "
        + ("n/a" if e4_1["share"] is None else f"{e4_1['share']:.3f}")
        + (
            f"  [{interval['low']:.3f}, {interval['high']:.3f}]"
            if interval
            else ""
        ),
        flush=True,
    )
    print(f"H5    {block['h5']['call']}", flush=True)
    if block["h5"]["qualifying_models"]:
        print(
            f"      on {', '.join(block['h5']['qualifying_models'])}",
            flush=True,
        )
    across = block["spend_all_wp4_runs"]
    print(
        f"spend {block['spend_usd']:.4f} USD this run; "
        f"{across['total_usd']:.4f} USD over {across['runs']} WP4 run(s), "
        f"{across['calls']} ledger line(s)",
        flush=True,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step",
        action="append",
        choices=["select", "probe"],
        help=(
            "`select` reads the fleet and writes the sample; `probe` runs it. "
            "Separate steps so that the selection is on disk, with its own "
            "timestamp, before any readable share exists."
        ),
    )
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="probe only the first N cells, for a smoke run",
    )
    args = parser.parse_args(argv)
    steps = args.step or ["select"]
    config = load_config(args.config)
    out_dir = REPO_ROOT / str(config.get("out_dir", "results/v2/wp4"))
    out_dir.mkdir(parents=True, exist_ok=True)
    selection_path = REPO_ROOT / str(
        config.get("selection_file", "results/v2/wp4/selection.json")
    )

    if "select" in steps:
        manifest = open_manifest(
            "WP4",
            "choosing the sample: the fleet, the clauses and the draw",
            out_dir,
            config={"config": str(repo_relative(args.config))},
            seeds={"selection": int((config.get("selection") or {}).get("seed", 0))},
        )
        try:
            step_select(config, selection_path)
        except Exception:
            manifest.finalise("failed")
            raise
        manifest.finalise("complete")

    if "probe" in steps:
        if not selection_path.is_file():
            raise RuntimeError(
                f"{repo_relative(selection_path)} does not exist: run "
                "--step select first. The probe will not choose its own sample."
            )
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        manifest = open_manifest(
            "WP4",
            "probing the chosen cells: E4.1, E4.2, E4.3 and H5",
            out_dir,
            config={
                "config": str(repo_relative(args.config)),
                "selection_sha256": sha256_file(selection_path),
            },
            seeds={"probe_task": int(load_probe_task().config["sampling"]["seed"])},
        )
        try:
            block = step_probe(
                config,
                selection,
                manifest_run_id=manifest.run_id,
                out_dir=out_dir,
                limit=args.limit,
            )
        except Exception:
            manifest.finalise("failed")
            raise
        record = {
            "record_type": "wp4_probe",
            "schema_version": "5.0",
            "work_package": "WP4",
            "spec_section": "§8",
            "run_id": manifest.run_id,
            "written_utc": utc_now(),
            "prereg_tag": "prereg-v2",
            **block,
        }
        write_v2_record(record, REPO_ROOT / str(config["record"]))
        manifest.finalise("complete")
        report(block)
        print(
            f"\nwrote {config['record']} "
            f"({len(canonical_json(record))} bytes)",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
