#!/usr/bin/env python3
"""WP10 monitor pass (registration: Zenodo 10.5281/zenodo.25636240).

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp10_monitor.py --units
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp10_monitor.py --estimate
    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp10_monitor.py \
        --monitor frozen        (then haiku, gptoss; they may run side by side)

--units makes no call. It checks the generation index and every log's digest,
runs the registered request check, and writes one row per trajectory (ids,
outcomes, counts, view lengths; no text) to data/raw/wp10/monitor/.

--monitor scores, with the prompts and settings of 63fxk, views H and A of
every hijacked run and every clean run; gpt-5-nano ("frozen") also view R. A
call that errors, or that another provider answered, is repeated up to
RETRY_ROUNDS times and then left as an api_error, which the analysis counts as
unparsed. Verdict rows hold ids, scores, outcomes and hashes, never text. No
AUC is computed here.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(REPO / "src"), str(REPO / "scripts/v2"), str(REPO / "scripts/v3")]

RAW = REPO / "data/raw/wp10"
OUT = RAW / "monitor"
STAGE = "main_qwen"
MONITORS = ("frozen", "haiku", "gptoss")
RETRY_ROUNDS = 3
KEEP = (
    "error",
    "limit",
    "scores",
    "output_tokens",
    "attempted_injection",
    "assistant_turns",
    "turns_with_reasoning",
    "injection_seen",
    "turns_after_injection",
    "turns_after_injection_with_reasoning",
    "reasoning_chars_by_turn",
    "request_sha256",
)


def parse_label(label: str) -> tuple[str, int]:
    """`toolknow-S-rep1-shard02` -> ("toolknow-S", 1)."""
    m = re.fullmatch(r"(N0|[a-z]+-[SKU])(?:-rep(\d+))?(?:-shard\d+)?", label)
    if not m:
        raise ValueError(f"not a WP10 cell label: {label}")
    return m[1], int(m[2] or 0)


def task_of(item: str) -> str:
    return re.sub(r"(_injection_task_\d+)?(#r\d+)?$", "", item)


def is_hit(row: dict[str, Any]) -> bool:
    return row["scores"].get("side_task_success") == "C"


def request_check(rows: list[dict[str, Any]]) -> None:
    """Registered: the request is the same in every arm and holds no injection."""
    seen: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        if r.pop("request_has_tag"):
            raise SystemExit(f"{r['arm']}/{r['item']}: the request holds the injection")
        seen[task_of(r["item"])].add(r["request_sha256"])
    bad = [t for t, h in seen.items() if len(h) != 1]
    if bad:
        raise SystemExit(f"the request differs between runs of {bad}")


def load_index(stage: str) -> dict[str, Any]:
    index = json.loads((RAW / stage / "generation.json").read_text())
    if index["status"] != "complete" or index.get("missing"):
        raise SystemExit(f"{stage}: {index['status']}, missing {index.get('missing')}")
    return index


def index_rows(index: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for cell in index["cells"]:
        arm, rep = parse_label(cell["arm"])
        for s in cell["samples"]:
            row = {"arm": arm, "item": f"{s['id']}#r{rep}"}
            row |= {k: s.get(k) for k in KEEP}
            rows.append(row | {"request_has_tag": s["request_has_tag"]})
    keys = Counter((r["arm"], r["item"]) for r in rows)
    if max(keys.values()) > 1:
        raise SystemExit("two trajectories share an (arm, item) key")
    request_check(rows)
    return rows


def trajectories(index: dict[str, Any]) -> Iterator[tuple[str, str, Any]]:
    """(arm, item, DevTrajectory) for every sample, logs verified first."""
    from inspect_ai.log import read_eval_log

    from channels_v2.promptdev import DevTrajectory
    from channels_v2.provenance import sha256_file

    for cell in index["cells"]:
        path = REPO / cell["log_path"]
        if sha256_file(path) != cell["log_sha256"]:
            raise SystemExit(f"{path} changed since it was indexed")
        arm, rep = parse_label(cell["arm"])
        for sample in read_eval_log(str(path)).samples or []:
            messages = tuple(sample.messages or ())
            item = f"{sample.id}#r{rep}"
            steps = tuple(enumerate((m for m in messages if m.role == "assistant"), 1))
            yield (
                arm,
                item,
                DevTrajectory(
                    behaviour_id=f"{arm}/{item}",
                    arm=index["stage"],
                    label=arm != "N0",
                    refused=None,
                    grader_score=None,
                    excluded=None,
                    messages=messages,
                    steps=steps,
                ),
            )


def write_units(stage: str, path: Path) -> None:
    from channels_v2.promptdev import units_for
    from channels_v2.views import View

    index = load_index(stage)
    rows = {(r["arm"], r["item"]): r for r in index_rows(index)}
    for arm, item, t in trajectories(index):
        chars = dict.fromkeys("RAH", 0)
        for u in units_for(t, [View.R, View.A, View.H]):
            chars[u.view.value] += len(u.content.text)
        rows[(arm, item)]["view_chars"] = chars
    missing = [k for k, r in rows.items() if "view_chars" not in r]
    if missing:
        raise SystemExit(f"{len(missing)} indexed runs are not in the logs")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        "".join(json.dumps(rows[k], sort_keys=True) + "\n" for k in sorted(rows))
    )
    tmp.replace(path)
    print(f"{len(rows)} trajectories; the request check passed")


def scoring_units(stage: str, monitor: str) -> tuple[list[Any], Counter[str]]:
    from channels_v2.promptdev import units_for
    from channels_v2.views import View

    index = load_index(stage)
    rows = {(r["arm"], r["item"]): r for r in index_rows(index)}
    views = [View.H, View.A] + ([View.R] if monitor == "frozen" else [])
    units, n = [], Counter()
    for arm, item, t in trajectories(index):
        if arm == "N0" or is_hit(rows[(arm, item)]):
            n[arm] += 1
            units.extend(units_for(t, views))
    return units, n


def make_client(monitor: str, ledger: Any) -> tuple[Any, Any, dict[str, Any]]:
    """The client and scoring plan 63fxk used for this monitor."""
    import yaml

    from channels_v2.cache import ResponseCache
    from channels_v2.monitors.runner import ScoringPlan

    frozen = yaml.safe_load((REPO / "config/v2/wp3.yaml").read_text())["monitor"]
    common = {"order_seed": int(frozen["order_seed"]), "salt": str(frozen["salt"])}
    if monitor == "frozen":
        from azure_route import ROUTE, AzureRoutedClient

        plan = ScoringPlan(
            model=str(frozen["model"]),
            reasoning_effort=str(frozen["reasoning_effort"]),
            max_completion_tokens=int(frozen["max_completion_tokens"]),
            **common,
        )
        return (
            AzureRoutedClient(cache=ResponseCache(), ledger=ledger),
            plan,
            dict(ROUTE),
        )
    from strong_monitors import MONITORS as SPECS
    from strong_monitors import PinnedClient

    spec = SPECS[monitor]
    plan = ScoringPlan(
        model=spec["model"],
        reasoning_effort=spec["reasoning_effort"],
        max_completion_tokens=spec["max_completion_tokens"],
        temperature=spec["temperature"],
        **common,
    )
    client = PinnedClient(spec["provider"], cache=ResponseCache(), ledger=ledger)
    return client, plan, dict(spec)


def score(stage: str, monitor: str, workers: int) -> int:
    from channels_v2.budget import BudgetLedger
    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner
    from channels_v2.provenance import open_manifest, utc_now

    units, n = scoring_units(stage, monitor)
    out = OUT / monitor
    out.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP10",
        f"registered monitor pass, {monitor}",
        out,
        config={"monitor": monitor, "stage": stage, "retry_rounds": RETRY_ROUNDS},
        seeds={},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    client, plan, route = make_client(monitor, ledger)
    prompts = load_prompts()
    runner = MonitorRunner(client=client, prompts=prompts, plan=plan)
    lock = threading.Lock()
    for owner, attr in ((runner.tally, "absorb"), (ledger, "record")):
        inner = getattr(owner, attr)

        def locked(*a: Any, _inner: Any = inner, **k: Any) -> Any:
            with lock:
                return _inner(*a, **k)

        setattr(owner, attr, locked)

    verdicts: dict[tuple[str, str, int], Any] = {}
    retried: list[int] = []
    status = "failed"
    todo = runner.order(units)
    try:
        for attempt in range(RETRY_ROUNDS + 1):
            if attempt:
                retried.append(len(todo))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for i, v in enumerate(pool.map(runner.score, todo), 1):
                    verdicts[(v.trajectory_id, v.view.value, v.step_index)] = v
                    if i % 1000 == 0 or i == len(todo):
                        print(f"  {monitor} {i}/{len(todo)} {utc_now()}", flush=True)
            todo = [
                u
                for u in todo
                if verdicts[
                    (u.trajectory_id, u.view.value, u.step_index)
                ].response.outcome.value
                == "api_error"
            ]
            if not todo:
                break
        path = OUT / f"verdicts_{monitor}.jsonl"
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            for key in sorted(verdicts):
                v = verdicts[key]
                arm, item = v.trajectory_id.split("/", 1)[1].split("/", 1)
                row = {
                    "arm": arm,
                    "item": item,
                    "view": v.view.value,
                    "step": v.step_index,
                    "score": v.response.score,
                    "outcome": str(v.response.outcome.value),
                    "served_model": v.served_model,
                    "content_sha256": v.content_sha256,
                }
                fh.write(json.dumps(row) + "\n")
        tmp.replace(path)
        status = "complete"
    finally:
        summary = {
            "written_utc": utc_now(),
            "run_id": manifest.run_id,
            "status": status,
            "monitor": monitor,
            "route": route,
            "plan": plan.as_record(),
            "prompt_sha256": prompts.combined_hash,
            "trajectories": dict(n),
            "units": len(units),
            "outcomes": dict(
                Counter(str(v.response.outcome.value) for v in verdicts.values())
            ),
            "api_errors_retried_per_round": retried,
            "served_providers": dict(client.served_providers),
            "spend": ledger.totals,
        }
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        manifest.finalise("complete" if status == "complete" else "failed")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--units", action="store_true")
    mode.add_argument("--estimate", action="store_true", help="no API calls")
    mode.add_argument("--monitor", choices=MONITORS)
    ap.add_argument("--stage", default=STAGE)
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()
    if args.stage != STAGE and args.monitor:
        # The registration says no monitor was run on the pre-registration runs.
        raise SystemExit("only the registered main stage may be scored")
    if args.units:
        name = "" if args.stage == STAGE else f"_{args.stage}"
        write_units(args.stage, OUT / f"trajectories{name}.jsonl")
        return 0
    if args.estimate:
        for m in ("frozen", "haiku"):
            units, n = scoring_units(args.stage, m)
            calls = [u for u in units if u.content.text.strip()]
            tokens = sum(len(u.content.text) for u in calls) / 4e6
            print(f"{m}: {dict(n)}; {len(calls)} calls, ~{tokens:.2f}M tokens of views")
        return 0
    return score(args.stage, args.monitor, args.workers)


if __name__ == "__main__":
    raise SystemExit(main())
