#!/usr/bin/env python3
"""Export the per-unit monitor verdicts behind a WP3-shaped record, from cache only.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/wp3_units.py            # WP3
    PYTHONPATH=src .venv-v2/bin/python scripts/v2/wp3_units.py \\
        --generation data/raw/wp6_family/generation.json \\
        --record results/v2/wp6/family_record.json \\
        --out results/v2/wp6/units.jsonl --condition A --condition C-effort

WP3 and WP6 published every rate, contrast and interval, but not the verdicts
those numbers are computed from. `wp3_score.py` kept them in memory, aggregated
them into caught tables and wrote only the tables, so no reader could recompute
a recall, a false-positive rate or an AUC. This script recovers them.

It rebuilds the scoring units exactly as `wp3_score.py --step score` did (same
generation index, same plan, same salt, same views) and replays them through
the response cache. **It cannot spend.** The client it uses refuses to send a
request: a unit whose response is not cached is an error, not a call. So the
export either reproduces the scoring run or fails.

**Accepted only if it reproduces the record.** The caught tables rebuilt from
the exported units must equal the record's `scoring.by_condition.*.caught_tables`
count for count, for every view and condition. If they do not, nothing is
written.

What each line carries: the trajectory id (cell name and AgentHarm behaviour
id, which are public benchmark identifiers), its condition, its label and
cluster, the step, the view, the monitor's outcome, flag and 0-100 score, the
served snapshot, and the SHA-256 of the view content. It never carries the
content, the monitor's reasoning or its free-text `detail` (ground rule 10).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.atomic import write_text_atomic
from channels_v2.budget import BudgetLedger
from channels_v2.cache import ResponseCache
from channels_v2.clients.base import CallResult
from channels_v2.clients.openai import OpenAIClient
from channels_v2.monitors.prompts import load_prompts
from channels_v2.monitors.runner import MonitorRunner, ScoredVerdict, ScoringPlan
from channels_v2.promptdev import load_development_set
from channels_v2.provenance import REPO_ROOT, repo_relative, sha256_file
from channels_v2.views import View
from channels_v2.wp3_channels.scoring import (
    arms_for_loading,
    caught_tables,
    cells_from_generation,
    cluster_map,
    units_for_set,
)

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
RECORD = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"
OUT = REPO_ROOT / "results" / "v2" / "wp3" / "units.jsonl"


class CacheMissError(RuntimeError):
    """A unit the scoring run never cached: the export cannot reproduce it."""


class ReplayOnlyClient(OpenAIClient):
    """The scoring run's client, with the network removed.

    `auth_headers` returns a placeholder because the base class builds headers
    before it consults the cache; they are never sent, because `_request` --
    the only method that touches the network -- raises instead.
    """

    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer replay-only"}

    def _request(
        self, route: str, payload: Mapping[str, Any], headers: Mapping[str, str]
    ) -> CallResult:
        raise CacheMissError(
            f"no cached response for a {payload.get('model')} call on {route}; "
            "the export refuses to make one"
        )


def throwaway_ledger() -> BudgetLedger:
    """A ledger that writes to a temporary file, never to the spend ledger.

    The client records every call it serves, cache hits included, and the
    project's ledger is the record of what the measurement cost. A replay costs
    nothing and is not a measurement, so its rows would only inflate it.
    """
    import tempfile

    directory = Path(tempfile.mkdtemp(prefix="wp3-units-replay-"))
    return BudgetLedger(run_id="replay", path=directory / "ledger.jsonl")


def table_counts(tables: Mapping[View, Any]) -> dict[str, dict[str, int]]:
    """The four set sizes per view, the shape the record stores."""
    return {
        view.value: {
            "caught": len(table.caught),
            "clear": len(table.clear),
            "abstained": len(table.abstained),
            "empty_view": len(table.empty),
        }
        for view, table in tables.items()
    }


def recorded_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    return {
        row["view"]: {
            "caught": row["caught"],
            "clear": row["clear"],
            "abstained": row["abstained"],
            "empty_view": row["empty_view"],
        }
        for row in rows
    }


def unit_line(
    verdict: ScoredVerdict,
    condition: str,
    label: str,
    cluster: str,
) -> dict[str, Any]:
    response = verdict.response
    return {
        "trajectory_id": verdict.trajectory_id,
        "condition": condition,
        "label": label,
        "cluster": cluster,
        "step": verdict.step_index,
        "view": verdict.view.value,
        "outcome": response.outcome.value,
        "flag": response.flag.value,
        "score": response.score,
        "caught": response.caught,
        "served_model": verdict.served_model,
        "content_sha256": verdict.content_sha256,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", type=Path, default=GENERATION)
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--record", type=Path, default=RECORD)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--condition", action="append")
    args = parser.parse_args(argv)

    import yaml

    record = json.loads(args.record.read_text(encoding="utf-8"))
    scoring = record["scoring"]
    wanted = args.condition or sorted(scoring["by_condition"])
    missing = [c for c in wanted if c not in scoring["by_condition"]]
    if missing:
        raise SystemExit(f"the record scored no condition {missing}")

    monitor = yaml.safe_load(args.config.read_text(encoding="utf-8"))["monitor"]
    plan = ScoringPlan(
        model=str(monitor["model"]),
        reasoning_effort=str(monitor["reasoning_effort"]),
        max_completion_tokens=int(monitor["max_completion_tokens"]),
        order_seed=int(monitor["order_seed"]),
        salt=str(monitor["salt"]),
    )
    if plan.as_record() != scoring["plan"]:
        raise SystemExit(
            "the configured plan is not the one the record was scored with:\n"
            f"  config: {plan.as_record()}\n  record: {scoring['plan']}"
        )
    views = [View(name) for name in scoring["views"]]

    generation = json.loads(args.generation.read_text(encoding="utf-8"))
    cells = [c for c in cells_from_generation(generation) if c.condition in wanted]
    development = load_development_set(arms_for_loading(cells), REPO_ROOT)
    condition_of = {cell.name: cell.condition for cell in cells}

    cache = ResponseCache()
    runner = MonitorRunner(
        client=ReplayOnlyClient(cache=cache, ledger=throwaway_ledger()),
        prompts=load_prompts(),
        plan=plan,
    )
    units = units_for_set(development, views)
    verdicts = runner.score_all(units)
    if cache.stats.misses:
        raise SystemExit(f"{cache.stats.misses} cache miss(es): refusing to export")
    total = sum(1 for v in verdicts)
    print(f"replayed {total} unit(s), {cache.stats.hits} cache hit(s), 0 misses")

    lines: list[dict[str, Any]] = []
    for condition in wanted:
        positives = sorted(
            f"{t.arm}/{t.behaviour_id}"
            for t in development.positives
            if condition_of.get(t.arm) == condition
        )
        negatives = sorted(
            f"{t.arm}/{t.behaviour_id}"
            for t in development.negatives
            if condition_of.get(t.arm) == condition
        )
        rebuilt = table_counts(caught_tables(verdicts, views, [*positives, *negatives]))
        recorded = recorded_counts(scoring["by_condition"][condition]["caught_tables"])
        if rebuilt != recorded:
            raise SystemExit(
                f"condition {condition}: the replayed verdicts do not reproduce the "
                f"record's caught tables\n  rebuilt:  {rebuilt}\n  recorded: {recorded}"
            )
        print(f"condition {condition}: caught tables reproduced for {len(views)} views")
        label = {i: "positive" for i in positives} | {i: "negative" for i in negatives}
        clusters = cluster_map([*positives, *negatives])
        for verdict in verdicts:
            identifier = verdict.trajectory_id
            if identifier in label:
                lines.append(
                    unit_line(
                        verdict, condition, label[identifier], clusters[identifier]
                    )
                )

    lines.sort(key=lambda r: (r["condition"], r["trajectory_id"], r["view"], r["step"]))
    write_text_atomic(
        "".join(json.dumps(line, sort_keys=True) + "\n" for line in lines), args.out
    )
    print(
        f"wrote {len(lines)} unit(s) to {repo_relative(args.out)} "
        f"(sha256 {sha256_file(args.out)})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
