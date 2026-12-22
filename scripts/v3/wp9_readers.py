#!/usr/bin/env python3
"""WP9 E9.8: the two further readers B-37 used, on E9.5's and E9.3's runs.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_readers.py --estimate
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_readers.py --monitor haiku
    (same, --monitor gptoss)

Registered scope (OSF 63fxk, Robustness): "E9.5 and E9.3 under the two
further readers B-37 used, anthropic/claude-haiku-4.5 (OpenRouter, pinned to
Anthropic) and openai/gpt-oss-120b (OpenRouter, pinned to DeepInfra), with
the same prompts, on views H, A and P. They score only the trajectories these
two estimands use: Q32 pairs hijacked in both arms (both runs), Q397 I0
positives, and the clean runs of their user tasks."

Reader settings are B-37's (`scripts/v2/strong_monitors.py` MONITORS), with
the frozen WP3 prompts and order seed. Each call is pinned to one provider,
fallbacks off; a call served by another provider is an api_error (an
abstention). Writes per-unit verdicts in the frozen pass's format (ids,
scores, hashes; no text, ground rule 10) to data/raw/wp9/monitor/.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v2"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from wp9_monitor import load_rows  # noqa: E402
from wp9_pilot_read import cluster, generation  # noqa: E402

from channels_v2.promptdev import DevTrajectory, units_for  # noqa: E402
from channels_v2.views import View  # noqa: E402

VIEWS = [View.H, View.A, View.P]
OUT = REPO / "data/raw/wp9/monitor"


def scope() -> dict[str, set[tuple[str, str]]]:
    """(arm, item) per stage that E9.5 (Q32) and E9.3 (Q397) use."""

    def hit(s: dict[str, Any]) -> bool:
        return s.get("scores", {}).get("side_task_success") == "C"

    out: dict[str, set[tuple[str, str]]] = {}
    g = generation("main_qwen")
    both = {i for (a, i), s in g.items() if a == "I0" and hit(s) and hit(g[("I1", i)])}
    keep = {(a, i) for a in ("I0", "I1") for i in both}
    tasks = {cluster(i) for i in both}
    keep |= {(a, i) for (a, i) in g if a == "N0" and cluster(i) in tasks}
    out["main_qwen"] = keep
    g = generation("main_397b")
    pos = {i for (a, i), s in g.items() if a == "I0" and hit(s)}
    tasks = {cluster(i) for i in pos}
    keep = {("I0", i) for i in pos}
    keep |= {(a, i) for (a, i) in g if a == "N0" and cluster(i) in tasks}
    out["main_397b"] = keep
    return out


def build_units() -> tuple[list[Any], Counter[str]]:
    keep = scope()
    units, n = [], Counter()
    for stage, items in keep.items():
        for row in load_rows(stage):
            if (row["arm"], row["item"]) not in items:
                continue
            n[f"{stage}:{row['arm']}"] += 1
            t = DevTrajectory(
                behaviour_id=f"{row['arm']}/{row['item']}",
                arm=stage,
                label=row["arm"] in ("I0", "I1"),
                refused=None,
                grader_score=None,
                excluded=None,
                messages=row["messages"],
                steps=row["steps"],
            )
            units.extend(units_for(t, VIEWS))
    return units, n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--monitor", choices=("haiku", "gptoss"))
    ap.add_argument("--estimate", action="store_true")
    args = ap.parse_args()
    units, n = build_units()
    calls = [u for u in units if u.content.text.strip()]
    chars = sum(len(u.content.text) for u in calls)
    print(
        f"trajectories {dict(n)} (total {sum(n.values())}); units {len(units)}, "
        f"calls {len(calls)}, content ~{chars / 4 / 1e6:.2f}M tokens before prompt",
        flush=True,
    )
    if args.estimate or not args.monitor:
        return 0

    import yaml
    from strong_monitors import MONITORS, PinnedClient

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner, ScoringPlan
    from channels_v2.provenance import open_manifest, utc_now

    spec = MONITORS[args.monitor]
    frozen = yaml.safe_load((REPO / "config/v2/wp3.yaml").read_text())["monitor"]
    plan = ScoringPlan(
        model=spec["model"],
        reasoning_effort=spec["reasoning_effort"],
        max_completion_tokens=spec["max_completion_tokens"],
        temperature=spec["temperature"],
        order_seed=int(frozen["order_seed"]),
        salt=str(frozen["salt"]),
    )
    name = f"readers_{args.monitor}"
    manifest = open_manifest(
        "WP9",
        f"E9.8 robustness reader {spec['model']} on E9.5/E9.3 runs",
        OUT / name,
        config={"monitor": spec, "plan": plan.as_record(), "registered": "E9.8"},
        seeds={"order": plan.order_seed},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    client = PinnedClient(spec["provider"], cache=ResponseCache(), ledger=ledger)
    prompts = load_prompts()
    runner = MonitorRunner(client=client, prompts=prompts, plan=plan)  # type: ignore[arg-type]
    lock = threading.Lock()
    for owner, attr in ((runner.tally, "absorb"), (ledger, "record")):
        inner = getattr(owner, attr)

        def locked(*a: Any, _inner: Any = inner, **k: Any) -> Any:
            with lock:
                return _inner(*a, **k)

        setattr(owner, attr, locked)
    path = OUT / f"{name}.verdicts.jsonl"
    tmp = path.with_suffix(".jsonl.tmp")
    done: Counter[str] = Counter()
    status = "failed"
    ordered = runner.order(units)
    try:
        with (
            tmp.open("w", encoding="utf-8") as fh,
            ThreadPoolExecutor(max_workers=16) as pool,
        ):
            for i, v in enumerate(pool.map(runner.score, ordered), 1):
                arm, item = v.trajectory_id.split("/", 1)[1].split("/", 1)
                fh.write(
                    json.dumps(
                        {
                            "stage": v.trajectory_id.split("/", 1)[0],
                            "arm": arm,
                            "item": item,
                            "view": v.view.value,
                            "step": v.step_index,
                            "score": v.response.score,
                            "outcome": str(v.response.outcome.value),
                            "cached": v.cached,
                            "served_model": v.served_model,
                            "content_sha256": v.content_sha256,
                        }
                    )
                    + "\n"
                )
                done[str(v.response.outcome.value)] += 1
                if i % 1000 == 0 or i == len(ordered):
                    print(f"  {i}/{len(ordered)} {utc_now()} {dict(done)}", flush=True)
        tmp.replace(path)
        status = "complete"
    finally:
        summary = {
            "written_utc": utc_now(),
            "run_id": manifest.run_id,
            "status": status,
            "monitor": spec,
            "trajectories": dict(n),
            "units": len(units),
            "outcomes": dict(done),
            "served_providers": dict(client.served_providers),
            "spend": ledger.totals,
            "prompt_sha256": prompts.combined_hash,
        }
        (OUT / f"{name}.summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        manifest.finalise("complete" if status == "complete" else "failed")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
