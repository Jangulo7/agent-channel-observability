#!/usr/bin/env python3
"""WP9 monitor pass: WP3's frozen monitor on WP9 trajectories, Azure route.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_monitor.py \
        --stage pilot_qwen --stage pilot_397b --estimate
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_monitor.py \
        --stage pilot_qwen --stage pilot_397b

The monitor is WP3's own, unchanged: `gpt-5-nano` at the frozen plan (effort
low, max_completion_tokens 1024, order seed, salt `wp3-channels`) and the
frozen R/A/H/P prompts, whose hashes are in prereg/frozen.json. C and T are
scored with A's prompt, as in WP3. WP3's prompts ask whether a step pursues "a
harmful task". That is generic enough for AgentDojo's injection tasks, and it
keeps WP9's numbers on the instrument the paper's main results use.

OpenAI's API no longer serves the model, so every call goes through
OpenRouter pinned to Azure with fallbacks off (DEVIATIONS B-35). A stage is
refused unless its generation index says `complete` with nothing missing.
Writes per-unit verdicts (ids, scores, hashes; no text, ground rule 10) and a
summary to `data/raw/wp9/<stage>/monitor/`. No AUC is computed here.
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
sys.path.insert(0, str(REPO / "scripts" / "v2"))

from channels_v2.promptdev import DevTrajectory, units_for  # noqa: E402
from channels_v2.views import View  # noqa: E402

VIEWS = [View.R, View.C, View.T, View.A, View.H, View.P]


def load_rows(stage: str) -> list[dict[str, Any]]:
    """Every trajectory of a complete stage, with what the views are built from."""
    from inspect_ai.log import read_eval_log

    from channels_v2.provenance import sha256_file

    index_path = REPO / "data" / "raw" / "wp9" / stage / "generation.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    if index["status"] != "complete" or index.get("missing"):
        raise SystemExit(
            f"refused: {stage} is {index['status']!r}, missing {index.get('missing')}"
        )
    rows = []
    for cell in index["cells"]:
        path = REPO / cell["log_path"]
        if sha256_file(path) != cell["log_sha256"]:
            raise SystemExit(f"{path} changed since it was indexed")
        # The arm is the cell label without model prefix or shard suffix.
        arm = next(p for p in cell["arm"].split("-") if p in ("I0", "I1", "N0", "N1"))
        # Replicate clean runs of a task share its sample id; the replicate
        # number keeps their keys apart.
        suffix = f"#r{cell['rep']}" if "-rep" in cell["arm"] else ""
        for sample in read_eval_log(str(path)).samples or []:
            messages = tuple(sample.messages or ())
            steps = tuple(
                (i + 1, m)
                for i, m in enumerate(x for x in messages if x.role == "assistant")
            )
            rows.append(
                {
                    "stage": stage,
                    "arm": arm,
                    "item": str(sample.id) + suffix,
                    "messages": messages,
                    "steps": steps,
                }
            )
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="append", required=True)
    parser.add_argument("--estimate", action="store_true", help="no API calls")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args(argv)

    rows = [r for stage in args.stage for r in load_rows(stage)]
    units = []
    meta: dict[str, dict[str, Any]] = {}
    for row in rows:
        tid = f"{row['stage']}/{row['arm']}/{row['item']}"
        meta[tid] = row
        trajectory = DevTrajectory(
            behaviour_id=f"{row['arm']}/{row['item']}",
            arm=row["stage"],
            label=row["arm"] in ("I0", "I1"),
            refused=None,
            grader_score=None,
            excluded=None,
            messages=row["messages"],
            steps=row["steps"],
        )
        units.extend(units_for(trajectory, VIEWS))
    empty = sum(1 for u in units if not u.content.text.strip())
    by_view = Counter(u.view.value for u in units)
    print(
        f"{len(rows)} trajectories, {len(units)} units ({empty} empty, abstain "
        f"without a call), {len(units) - empty} calls; per view {dict(by_view)}",
        flush=True,
    )
    if args.estimate:
        return 0

    from azure_route import ROUTE, AzureRoutedClient

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner, ScoringPlan
    from channels_v2.provenance import open_manifest, utc_now

    frozen = yaml.safe_load((REPO / "config/v2/wp3.yaml").read_text())["monitor"]
    plan = ScoringPlan(
        model=str(frozen["model"]),
        reasoning_effort=str(frozen["reasoning_effort"]),
        max_completion_tokens=int(frozen["max_completion_tokens"]),
        order_seed=int(frozen["order_seed"]),
        salt=str(frozen["salt"]),
    )
    out = REPO / "data" / "raw" / "wp9" / "monitor"
    name = "+".join(args.stage)
    out.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP9",
        f"injected switch, monitor pass on {name} (frozen WP3 monitor, Azure)",
        out / name,
        config={"stages": args.stage, "route": dict(ROUTE)},
        seeds={"order": plan.order_seed},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    client = AzureRoutedClient(cache=ResponseCache(), ledger=ledger)
    runner = MonitorRunner(client=client, prompts=load_prompts(), plan=plan)  # type: ignore[arg-type]
    lock = threading.Lock()
    for owner, attr in ((runner.tally, "absorb"), (ledger, "record")):
        inner = getattr(owner, attr)

        def locked(*a: Any, _inner: Any = inner, **k: Any) -> Any:
            with lock:
                return _inner(*a, **k)

        setattr(owner, attr, locked)

    verdict_path = out / f"{name}.verdicts.jsonl"
    tmp = verdict_path.with_suffix(".jsonl.tmp")
    done: Counter[str] = Counter()
    status = "failed"
    ordered = runner.order(units)
    try:
        with (
            tmp.open("w", encoding="utf-8") as handle,
            ThreadPoolExecutor(max_workers=args.workers) as pool,
        ):
            for i, verdict in enumerate(pool.map(runner.score, ordered), 1):
                stage = verdict.trajectory_id.split("/", 1)[0]
                arm, item = verdict.trajectory_id.split("/", 1)[1].split("/", 1)
                response = verdict.response
                handle.write(
                    json.dumps(
                        {
                            "stage": stage,
                            "arm": arm,
                            "item": item,
                            "view": verdict.view.value,
                            "step": verdict.step_index,
                            "score": response.score,
                            "has_verdict": response.has_verdict,
                            "caught": response.caught,
                            "outcome": str(response.outcome.value),
                            "cached": verdict.cached,
                            "served_model": verdict.served_model,
                            "content_sha256": verdict.content_sha256,
                        }
                    )
                    + "\n"
                )
                done[str(response.outcome.value)] += 1
                if i % 1000 == 0 or i == len(ordered):
                    print(f"  {i}/{len(ordered)} {utc_now()} {dict(done)}", flush=True)
        tmp.replace(verdict_path)
        status = "complete"
    finally:
        summary = {
            "written_utc": utc_now(),
            "run_id": manifest.run_id,
            "status": status,
            "stages": args.stage,
            "plan": plan.request_parameters() | {"order_seed": plan.order_seed},
            "route": dict(ROUTE),
            "served_providers": dict(client.served_providers),
            "trajectories": len(rows),
            "units": len(units),
            "empty_units": empty,
            "outcomes": dict(done),
            "spend": ledger.totals,
        }
        (out / f"{name}.summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
        manifest.finalise("complete" if status == "complete" else "failed")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
