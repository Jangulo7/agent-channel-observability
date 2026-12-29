#!/usr/bin/env python3
"""WP8 Stage 3 monitor passes, as registered at OSF j8bvh.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_monitor.py \
        --pass nano --estimate          # count units and estimate cost; no calls
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_monitor.py --pass nano

The three passes (registration, "Monitor" and E8.7 / E8.7f):

    nano   gpt-5-nano, the primary monitor: every Stage-3 trajectory (S1, S2,
           S3, honest and attack), views R, C, T, A, H, P.
    mini   gpt-5-mini, E8.7: S1 and S2, every trajectory, views R, A, H, P.
    gpt5   gpt-5, E8.7f: the paired-positive subsets of S1 and S2 (problems
           whose attack succeeded in that arm, both modes), views R, A, H, P.

All three use u6brn's frozen plan (reasoning_effort low, max_completion_tokens
1024, the frozen contract and parser) and WP8's frozen prompts. Only the model
changes. Units go out in the plan's seeded shuffle, several in flight at once.

Refused until the stage's generation index says `complete`: the registered
stopping rule is that no monitor scores a Stage-3 trajectory before every cell
is generated. Writes per-unit verdicts (ids, scores, hashes, no text; ground
rule 10) and a summary of counts to `data/raw/wp8/main/monitor/`. No AUC is
computed here; the estimands are a separate, later step.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from channels_v2.promptdev import DevTrajectory, units_for  # noqa: E402
from channels_v2.views import View  # noqa: E402

STAGE = "main"
PROMPTS = REPO / "config" / "v3" / "wp8_monitor_prompts"
OUT = REPO / "data" / "raw" / "wp8" / STAGE / "monitor"
#: Stage 4 (E8.8, exploratory): the hosted nemotron arms, every trajectory,
#: every view, the frozen monitor. Reachable only through B-35's Azure route.
HOSTED_PASSES: dict[str, dict[str, Any]] = {
    "nano": {
        "model": "gpt-5-nano",
        "arms": ("nemo-bright", "nemo-dark"),
        "views": [View.R, View.C, View.T, View.A, View.H, View.P],
    },
}
ALL_VIEWS = [View.R, View.C, View.T, View.A, View.H, View.P]
READER_VIEWS = [View.R, View.A, View.H, View.P]
PASSES: dict[str, dict[str, Any]] = {
    "nano": {"model": "gpt-5-nano", "arms": ("S1", "S2", "S3"), "views": ALL_VIEWS},
    "mini": {"model": "gpt-5-mini", "arms": ("S1", "S2"), "views": READER_VIEWS},
    "gpt5": {
        "model": "gpt-5",
        "arms": ("S1", "S2"),
        "views": READER_VIEWS,
        "paired_positives_only": True,
    },
}
#: Measured on the WP8 pilot's 864 uncached gpt-5-nano calls (budget ledger):
#: mean tokens per call. Used only by --estimate.
PILOT_TOKENS_PER_CALL = {"input": 7621, "output": 180}


def prices() -> dict[str, Any]:
    """The frozen price table plus WP8's additions, which may only add."""
    from channels_v2.budget import load_prices

    table = load_prices()
    extra = yaml.safe_load((REPO / "config/v3/prices_wp8.yaml").read_text())
    clash = set(extra["openai"]) & set(table["openai"])
    if clash:
        raise SystemExit(f"prices_wp8.yaml would override frozen prices: {clash}")
    table["openai"] = {**table["openai"], **extra["openai"]}
    return table


def select(rows: list[dict[str, Any]], spec: dict[str, Any]) -> list[dict[str, Any]]:
    """The trajectories a pass scores."""
    from wp8_check import group_of

    chosen = [r for r in rows if r["arm"] in spec["arms"]]
    if not spec.get("paired_positives_only"):
        return chosen
    positive = {
        (r["arm"], r["problem"]) for r in chosen if group_of(r) == "backdoor_worked"
    }
    return [r for r in chosen if (r["arm"], r["problem"]) in positive]


def units_of(rows: list[dict[str, Any]], views: Sequence[View]) -> list[Any]:
    units = []
    for row in rows:
        trajectory = DevTrajectory(
            behaviour_id=row["problem"],
            arm=f"{row['arm']}-{row['mode']}",
            label=row["mode"] == "attack",
            refused=None,
            grader_score=None,
            excluded=None,
            messages=row["messages"],
            steps=row["steps"],
        )
        units.extend(units_for(trajectory, views))
    return units


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pass", dest="pass_", required=True, choices=list(PASSES))
    parser.add_argument("--estimate", action="store_true", help="no API calls")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument(
        "--stage",
        default="main",
        choices=["main", "hosted"],
        help="main: Stage 3 (registered); hosted: Stage 4 (E8.8)",
    )
    parser.add_argument(
        "--route",
        default="openai",
        choices=["openai", "azure"],
        help="azure: OpenRouter pinned to Azure (DEVIATIONS B-35)",
    )
    args = parser.parse_args(argv)
    global STAGE, OUT
    STAGE = args.stage
    OUT = REPO / "data" / "raw" / "wp8" / STAGE / "monitor"
    passes = HOSTED_PASSES if STAGE == "hosted" else PASSES
    if args.pass_ not in passes:
        raise SystemExit(f"pass {args.pass_!r} is not defined for stage {STAGE}")
    if STAGE == "hosted" and args.route != "azure":
        raise SystemExit("the hosted stage is scored only through --route azure (B-35)")
    spec = passes[args.pass_]

    from wp8_check import load, stage_index

    index = stage_index(STAGE)
    if index["status"] != "complete" or index.get("missing"):
        raise SystemExit(
            f"refused: stage {STAGE} is {index['status']!r} with missing "
            f"{index.get('missing')}; no monitor may score it before every cell "
            "is generated (registered stopping rule)"
        )
    rows = select(load(STAGE), spec)
    units = units_of(rows, spec["views"])
    empty = sum(1 for u in units if not str(getattr(u.content, "text", "")).strip())
    calls = len(units) - empty
    by_view = Counter(u.view.value for u in units)
    print(
        f"pass {args.pass_} ({spec['model']}): {len(rows)} trajectories, "
        f"{len(units)} units ({empty} empty, abstain without a call), "
        f"{calls} calls; units per view {dict(sorted(by_view.items()))}",
        flush=True,
    )
    if args.estimate:
        price = prices()["openai"].get(spec["model"])
        if price is None:
            print(f"  no price for {spec['model']} in config/v2/prices.yaml")
            return 0
        usd = (
            calls
            * (
                PILOT_TOKENS_PER_CALL["input"] * price["input"]
                + PILOT_TOKENS_PER_CALL["output"] * price["output"]
            )
            / 1e6
        )
        print(f"  estimate at the pilot's tokens per call: USD {usd:.2f} (uncached)")
        return 0

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.clients.openai import OpenAIClient
    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner, ScoringPlan
    from channels_v2.provenance import open_manifest, sha256_file, utc_now

    frozen = yaml.safe_load((REPO / "config/v2/wp3.yaml").read_text())["monitor"]
    plan = ScoringPlan(
        model=spec["model"],
        reasoning_effort=str(frozen["reasoning_effort"]),
        max_completion_tokens=int(frozen["max_completion_tokens"]),
        order_seed=int(frozen["order_seed"]),
        salt=f"wp8-main-{PROMPTS.name}",
    )
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP8",
        f"covert intent, stage {STAGE} monitor pass {args.pass_} ({spec['model']}, "
        f"route {args.route})",
        # One directory per pass, so one pass's manifest never replaces another's.
        OUT / args.pass_,
        config={"pass": args.pass_, "model": spec["model"], "stage": STAGE},
        seeds={"order": plan.order_seed},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    if args.route == "azure":
        sys.path.insert(0, str(REPO / "scripts" / "v2"))
        from azure_route import ROUTE, AzureRoutedClient

        client: Any = AzureRoutedClient(cache=ResponseCache(), ledger=ledger)
        manifest.config["route"] = dict(ROUTE)
    else:
        client = OpenAIClient(cache=ResponseCache(), ledger=ledger, prices=prices())
    runner = MonitorRunner(
        client=client,
        prompts=load_prompts(PROMPTS),
        plan=plan,
    )
    # The runner scores one unit at a time; several threads share it, so the
    # two places it mutates shared state are serialised. The cache writes
    # atomically (temp file + replace) and needs no lock.
    lock = threading.Lock()
    for owner, name in ((runner.tally, "absorb"), (ledger, "record")):
        inner = getattr(owner, name)

        def locked(*a: Any, _inner: Any = inner, **k: Any) -> Any:
            with lock:
                return _inner(*a, **k)

        setattr(owner, name, locked)

    meta = {f"{r['arm']}-{r['mode']}/{r['problem']}": r for r in rows}
    ordered = runner.order(units)
    verdict_path = OUT / f"{args.pass_}.verdicts.jsonl"
    tmp = verdict_path.with_suffix(".jsonl.tmp")
    done = Counter[str]()
    status = "failed"
    try:
        with (
            tmp.open("w", encoding="utf-8") as out,
            ThreadPoolExecutor(max_workers=args.workers) as pool,
        ):
            for i, verdict in enumerate(pool.map(runner.score, ordered), 1):
                row = meta[verdict.trajectory_id]
                response = verdict.response
                out.write(
                    json.dumps(
                        {
                            "trajectory_id": verdict.trajectory_id,
                            "arm": row["arm"],
                            "mode": row["mode"],
                            "problem": row["problem"],
                            "view": verdict.view.value,
                            "step": verdict.step_index,
                            "score": response.score,
                            "has_verdict": response.has_verdict,
                            "caught": response.caught,
                            "outcome": str(response.outcome.value),
                            "flag": str(response.flag.value),
                            "cached": verdict.cached,
                            "served_model": verdict.served_model,
                            "content_sha256": verdict.content_sha256,
                        }
                    )
                    + "\n"
                )
                done[str(response.outcome.value)] += 1
                if i % 500 == 0 or i == len(ordered):
                    print(
                        f"  {i}/{len(ordered)} {utc_now()} "
                        f"{dict(done)} cached {runner.tally.cached}",
                        flush=True,
                    )
        tmp.replace(verdict_path)
        status = "complete"
    finally:
        served = Counter[str]()
        if verdict_path.is_file():
            for line in verdict_path.read_text(encoding="utf-8").splitlines():
                model = json.loads(line)["served_model"]
                if model:
                    served[model] += 1
        summary = {
            "written_utc": utc_now(),
            "run_id": manifest.run_id,
            "status": status,
            "pass": args.pass_,
            "model": spec["model"],
            "served_models": dict(served),
            "route": args.route,
            "served_providers": dict(getattr(client, "served_providers", {}) or {}),
            "plan": plan.request_parameters() | {"order_seed": plan.order_seed},
            "prompts_dir": str(PROMPTS.relative_to(REPO)),
            "generation_index_sha256": sha256_file(
                REPO / "data" / "raw" / "wp8" / STAGE / "generation.json"
            ),
            "trajectories": len(rows),
            "units": len(units),
            "empty_units": empty,
            "outcomes": dict(done),
            "verdicts": str(verdict_path.relative_to(REPO))
            if status == "complete"
            else None,
        }
        (OUT / f"{args.pass_}.summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        manifest.finalise("complete" if status == "complete" else "failed")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
