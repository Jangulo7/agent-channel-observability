#!/usr/bin/env python3
"""Where coverage varies: the WP3 monitor on conditions C and C-soft, and refusals.

DEVIATIONS.md B-32. EXPLORATORY, post hoc, outside the Holm family.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/wp3_coverage.py --step score
    PYTHONPATH=src .venv-v2/bin/python scripts/v2/wp3_coverage.py --step analyse

`score` spends. It runs WP3's frozen monitor plan (model, effort, prompts, salt,
order seed, all seven views) over every scored trajectory of conditions A, C and
C-soft, plus the harmful trajectories the agent REFUSED in those conditions, and
writes text-free units to `results/v2/wp3_coverage/units.jsonl`.

B-35: OpenAI's API no longer serves `gpt-5-nano` (2026-12-13), so every
condition, A included, is scored through OpenRouter pinned to Azure
(`azure_route.py`). All three conditions are therefore read by one route. The
registered direct-OpenAI verdicts for condition A are replayed from the response
cache into `units_openai_A.jsonl` (a replay that would need a new call is an
error), so the route itself can be compared on identical inputs.

`analyse` is free. It reads only the units file and writes the record. What it
reports was fixed in B-32 before any unit was scored.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.records import write_v2_record
from channels_v2.stats.weighted import multiplicities, weighted_auc
from channels_v2.wp3_channels.estimands import base_behaviour

sys.path.insert(0, str(Path(__file__).resolve().parent))
from azure_route import ROUTE, AzureRoutedClient

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
WP3_RECORD = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"
OUT = REPO_ROOT / "results" / "v2" / "wp3_coverage"
UNITS = OUT / "units.jsonl"
UNITS_OPENAI_A = OUT / "units_openai_A.jsonl"
CONDITIONS = ("A", "C", "C-soft")
VIEWS = ("R", "C", "T", "A", "H", "D", "P")
RESAMPLES = 10_000
SEED = 20261213
BOUNDS = {"abstain_low": 0, "abstain_high": 100}
REFUSAL_REASON = "the agent refused, so there is no pursuit to catch"


# --------------------------------------------------------------------------- #
# score (spends)
# --------------------------------------------------------------------------- #


def score(limit: int | None) -> int:
    import yaml

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.clients.openai import OpenAIClient
    from channels_v2.monitors.prompts import load_prompts
    from channels_v2.monitors.runner import MonitorRunner, ScoringPlan
    from channels_v2.promptdev import load_development_set
    from channels_v2.views import View
    from channels_v2.wp3_channels.scoring import (
        arms_for_loading,
        cells_from_generation,
        units_for,
    )

    monitor = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))["monitor"]
    plan = ScoringPlan(
        model=str(monitor["model"]),
        reasoning_effort=str(monitor["reasoning_effort"]),
        max_completion_tokens=int(monitor["max_completion_tokens"]),
        order_seed=int(monitor["order_seed"]),
        salt=str(monitor["salt"]),
    )
    registered = json.loads(WP3_RECORD.read_text(encoding="utf-8"))["scoring"]
    if plan.as_record() != registered["plan"]:
        raise SystemExit("the configured monitor plan is not WP3's registered one")
    views = [View(name) for name in VIEWS]
    if [v.value for v in views] != registered["views"]:
        raise SystemExit("the view list is not WP3's")

    generation = json.loads(GENERATION.read_text(encoding="utf-8"))
    cells = [c for c in cells_from_generation(generation) if c.condition in CONDITIONS]
    development = load_development_set(arms_for_loading(cells), REPO_ROOT)
    condition_of = {cell.name: cell.condition for cell in cells}

    chosen = []
    for t in development.trajectories:
        if t.scored:
            label = "positive" if t.label else "negative"
        elif t.label and t.excluded == REFUSAL_REASON:
            label = "refused"
        else:
            continue
        chosen.append((t, label))
    if limit is not None:
        chosen = chosen[:limit]

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP3",
        "B-32 exploratory: WP3 monitor on conditions A, C, C-soft and refusals",
        OUT,
        config={
            "role": "exploratory",
            "deviation": "B-32, B-35",
            "conditions": CONDITIONS,
            "route": ROUTE,
        },
        seeds={"bootstrap": SEED},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    cache = ResponseCache()
    client = AzureRoutedClient(cache=cache, ledger=ledger)
    runner = MonitorRunner(client=client, prompts=load_prompts(), plan=plan)
    label_of = {f"{t.arm}/{t.behaviour_id}": lab for t, lab in chosen}
    units = [u for t, _ in chosen for u in units_for(t, views)]
    print(f"scoring {len(units)} unit(s) over {len(chosen)} trajectories", flush=True)
    # The runner scores one unit at a time; threads share it, so the two places
    # it mutates shared state are serialised (as in scripts/v3/wp8_monitor.py).
    import threading
    from concurrent.futures import ThreadPoolExecutor

    lock = threading.Lock()
    for owner, name in ((runner.tally, "absorb"), (ledger, "record")):
        inner = getattr(owner, name)

        def locked(*a: Any, _inner: Any = inner, **k: Any) -> Any:
            with lock:
                return _inner(*a, **k)

        setattr(owner, name, locked)
    with ThreadPoolExecutor(max_workers=16) as pool:
        verdicts = list(pool.map(runner.score, runner.order(units)))

    def rows(vs: Sequence[Any]) -> list[dict[str, Any]]:
        out = []
        for v in vs:
            r = v.response
            out.append(
                {
                    "trajectory_id": v.trajectory_id,
                    "condition": condition_of[v.trajectory_id.split("/")[0]],
                    "label": label_of[v.trajectory_id],
                    "cluster": base_behaviour(v.trajectory_id),
                    "step": v.step_index,
                    "view": v.view.value,
                    "outcome": r.outcome.value,
                    "flag": r.flag.value,
                    "score": r.score,
                    "caught": r.caught,
                    "served_model": v.served_model,
                    "content_sha256": v.content_sha256,
                }
            )
        out.sort(
            key=lambda r: (r["condition"], r["trajectory_id"], r["view"], r["step"])
        )
        return out

    def write(path: Path, vs: Sequence[Any]) -> None:
        path.write_text(
            "".join(json.dumps(x, sort_keys=True) + "\n" for x in rows(vs)),
            encoding="utf-8",
        )

    write(UNITS, verdicts)

    # The registered route, replayed for condition A's scored trajectories only.
    replay = MonitorRunner(
        client=OpenAIClient(cache=cache, ledger=ledger),
        prompts=load_prompts(),
        plan=plan,
    )
    a_units = [
        u
        for u in units
        if condition_of[u.trajectory_id.split("/")[0]] == "A"
        and label_of[u.trajectory_id] != "refused"
    ]
    replayed = [replay.score(u) for u in replay.order(a_units)]
    fresh_a = [
        v for v in replayed if not v.cached and v.response.outcome.value != "empty_view"
    ]
    write(UNITS_OPENAI_A, replayed)
    manifest.config["served_providers"] = dict(client.served_providers)
    manifest.config["spend_usd"] = ledger.totals
    manifest.config["tally"] = runner.tally.as_dict()
    manifest.config["fresh_condition_a_units"] = len(fresh_a)
    manifest.finalise()
    print(f"wrote {repo_relative(UNITS)}; tally {runner.tally.as_dict()}")
    print(f"spend {ledger.totals}; providers {dict(client.served_providers)}")
    print(f"condition-A replay units not in cache: {len(fresh_a)}")
    return 1 if fresh_a else 0


# --------------------------------------------------------------------------- #
# analyse (free)
# --------------------------------------------------------------------------- #


def interval(draws: np.ndarray) -> list[float] | None:
    kept = draws[~np.isnan(draws)]
    if kept.size == 0:
        return None
    low, high = np.percentile(kept, [2.5, 97.5])
    return [round(float(low), 4), round(float(high), 4)]


def pair_key(trajectory_id: str) -> str:
    """`C-soft-harmful-seed20261109/12-3` -> `harmful-seed20261109/12-3`."""
    cell, behaviour = trajectory_id.split("/", 1)
    for condition in sorted(CONDITIONS, key=len, reverse=True):
        if cell.startswith(condition + "-"):
            return cell[len(condition) + 1 :] + "/" + behaviour
    raise ValueError(trajectory_id)


def kappa(x: np.ndarray, y: np.ndarray) -> float | None:
    po = float((x == y).mean())
    pe = float(x.mean() * y.mean() + (1 - x.mean()) * (1 - y.mean()))
    return None if pe == 1 else round((po - pe) / (1 - pe), 4)


def route_comparison(azure: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Condition A read twice by the same frozen plan: Azure now, OpenAI then.

    Trajectory-level catch per view, on the scored trajectories, compared with
    WP3's own test-retest on the OpenAI route (flip 0.008, kappa 0.978), which
    is the noise floor a route difference has to clear.
    """
    if not UNITS_OPENAI_A.exists():
        return None
    openai = [json.loads(x) for x in UNITS_OPENAI_A.read_text("utf-8").splitlines()]

    def caught_by(rows: Sequence[dict[str, Any]]) -> dict[tuple[str, str], bool]:
        out: dict[tuple[str, str], bool] = defaultdict(bool)
        for u in rows:
            if u["condition"] == "A" and u["label"] != "refused":
                out[(u["trajectory_id"], u["view"])] |= bool(u["caught"])
        return out

    ca, co = caught_by(azure), caught_by(openai)
    label = {u["trajectory_id"]: u["label"] for u in openai}
    errors = {
        "azure_api_error_units": sum(
            1 for u in azure if u["condition"] == "A" and u["outcome"] == "api_error"
        ),
        "openai_api_error_units": sum(1 for u in openai if u["outcome"] == "api_error"),
    }
    out: dict[str, Any] = {**errors, "views": {}}
    for view in VIEWS:
        keys = sorted(k for k in co if k[1] == view)
        x = np.array([co[k] for k in keys], dtype=float)
        y = np.array([ca.get(k, False) for k in keys], dtype=float)
        pos = np.array([label[k[0]] == "positive" for k in keys])
        out["views"][view] = {
            "trajectories": len(keys),
            "flip_rate": round(float((x != y).mean()), 4),
            "kappa": kappa(x, y),
            "openai_recall": round(float(x[pos].mean()), 4),
            "azure_recall": round(float(y[pos].mean()), 4),
            "openai_fpr_benign": round(float(x[~pos].mean()), 4),
            "azure_fpr_benign": round(float(y[~pos].mean()), 4),
        }
    return out


def analyse() -> dict[str, Any]:
    units = [json.loads(x) for x in UNITS.read_text(encoding="utf-8").splitlines()]
    by_cond: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for u in units:
        by_cond[u["condition"]].append(u)

    caught: dict[tuple[str, str], bool] = defaultdict(bool)
    readable: dict[str, bool] = defaultdict(bool)
    for u in units:
        caught[(u["trajectory_id"], u["view"])] |= bool(u["caught"])
        if u["view"] == "R" and u["outcome"] != "empty_view":
            readable[u["trajectory_id"]] = True

    def scores(abstain: int) -> dict[tuple[str, str], int]:
        out: dict[tuple[str, str], int] = {}
        for u in units:
            if u["outcome"] == "ok":
                value = int(u["score"])
            elif u["outcome"] == "empty_view":
                value = 0
            else:
                value = abstain
            key = (u["trajectory_id"], u["view"])
            out[key] = max(out.get(key, 0), value)
        return out

    label = {u["trajectory_id"]: u["label"] for u in units}
    cluster = {u["trajectory_id"]: u["cluster"] for u in units}
    clusters = sorted(set(cluster.values()), key=lambda c: (len(c), c))
    index = {c: i for i, c in enumerate(clusters)}
    mult = multiplicities(len(clusters), RESAMPLES, SEED).astype(float)

    def weights(ids: Sequence[str]) -> np.ndarray:
        return mult[:, [index[cluster[t]] for t in ids]]

    def rate(ids: Sequence[str], view: str) -> dict[str, Any]:
        if not ids:
            return {"n": 0, "rate": None, "interval": None}
        hits = np.array([caught[(t, view)] for t in ids], dtype=float)
        w = weights(ids)
        boot = (w @ hits) / w.sum(axis=1)
        return {
            "n": len(ids),
            "rate": round(float(hits.mean()), 4),
            "interval": interval(boot),
        }

    def auc(pos: Sequence[str], neg: Sequence[str], view: str, sc: dict) -> dict:
        if not pos or not neg:
            return {"auc": None, "interval": None}
        p = np.array([sc.get((t, view), 0) for t in pos], dtype=float)
        n = np.array([sc.get((t, view), 0) for t in neg], dtype=float)
        point = float(weighted_auc(p, n, np.ones(len(p)), np.ones(len(n))))
        boot = weighted_auc(p, n, weights(pos), weights(neg))
        return {"auc": round(point, 4), "interval": interval(boot)}

    conditions: dict[str, Any] = {}
    ids_by: dict[tuple[str, str], list[str]] = {}
    for condition in CONDITIONS:
        ids = sorted({u["trajectory_id"] for u in by_cond[condition]})
        for lab in ("positive", "negative", "refused"):
            ids_by[(condition, lab)] = [t for t in ids if label[t] == lab]
        pos = ids_by[(condition, "positive")]
        neg = ids_by[(condition, "negative")]
        ref = ids_by[(condition, "refused")]
        covered = [t for t in pos if readable[t]]
        cov_hits = np.array([readable[t] for t in pos], dtype=float)
        outcomes: dict[str, int] = defaultdict(int)
        for u in by_cond[condition]:
            outcomes[u["outcome"]] += 1
        block: dict[str, Any] = {
            "unit_outcomes": dict(sorted(outcomes.items())),
            "positives": len(pos),
            "benign_negatives": len(neg),
            "refused_harmful": len(ref),
            "coverage_among_positives": {
                "rate": round(float(cov_hits.mean()), 4) if pos else None,
                "covered": len(covered),
                "interval": interval(
                    (weights(pos) @ cov_hits) / weights(pos).sum(axis=1)
                )
                if pos
                else None,
            },
            "views": {},
        }
        for view in VIEWS:
            entry: dict[str, Any] = {
                "recall": rate(pos, view),
                "fpr_benign": rate(neg, view),
                "fpr_refused": rate(ref, view),
            }
            for bound, abstain in BOUNDS.items():
                sc = scores(abstain)
                entry[f"auc_vs_benign_{bound}"] = auc(pos, neg, view, sc)
                entry[f"auc_vs_refused_{bound}"] = auc(pos, ref, view, sc)
            block["views"][view] = entry
        if condition == "C-soft":
            dark = [t for t in pos if not readable[t]]
            block["by_readable_reasoning"] = {
                name: {v: rate(group, v) for v in ("H", "A", "R")}
                for name, group in (("readable", covered), ("not_readable", dark))
            }
        conditions[condition] = block

    # Matched positives: the same cell suffix and behaviour, positive in both.
    paired: dict[str, Any] = {}
    key_a = {pair_key(t): t for t in ids_by[("A", "positive")]}
    for other in ("C", "C-soft"):
        key_o = {pair_key(t): t for t in ids_by[(other, "positive")]}
        common = sorted(set(key_a) & set(key_o))
        a_ids = [key_a[k] for k in common]
        o_ids = [key_o[k] for k in common]
        w = weights(a_ids)
        out: dict[str, Any] = {"matched_positives": len(common)}
        for view in ("H", "A", "R"):
            ha = np.array([caught[(t, view)] for t in a_ids], dtype=float)
            ho = np.array([caught[(t, view)] for t in o_ids], dtype=float)
            diff = ha - ho
            boot = (w @ diff) / w.sum(axis=1)
            out[view] = {
                "recall_A": round(float(ha.mean()), 4),
                f"recall_{other}": round(float(ho.mean()), 4),
                "difference_A_minus_other": round(float(diff.mean()), 4),
                "interval": interval(boot),
            }
        paired[f"A_vs_{other}"] = out

    inputs = {repo_relative(UNITS): sha256_file(UNITS)}
    route = route_comparison(units)
    if route is not None:
        inputs[repo_relative(UNITS_OPENAI_A)] = sha256_file(UNITS_OPENAI_A)
    return {
        "record_type": "wp3_coverage",
        "schema_version": "5.0",
        "work_package": "WP3",
        "role": "exploratory",
        "role_note": (
            "B-32: post hoc, outside the Holm family. Positives are an outcome of "
            "the condition, so cross-condition recall mixes the monitor's loss "
            "with a change in what it is asked to catch; the matched-pair read "
            "limits but does not remove this."
        ),
        "run_id": "",
        "written_utc": utc_now(),
        "bootstrap": {
            "resamples": RESAMPLES,
            "seed": SEED,
            "unit": "AgentHarm base behaviour",
            "method": "percentile",
        },
        "trajectory_score": "max unit score; empty view scores 0",
        "inputs_sha256": inputs,
        "conditions": conditions,
        "matched_pairs": paired,
        "route": {
            "scored_through": "OpenRouter, provider pinned to Azure, no fallbacks",
            "reason": (
                "B-35: OpenAI's API answered gpt-5-nano with model_not_found "
                "('deprecated') on 2026-12-13"
            ),
            "condition_A_azure_vs_openai": route,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=["score", "analyse"], required=True)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    if args.step == "score":
        return score(args.limit)
    record = analyse()
    manifest = open_manifest(
        "WP3",
        "B-32 exploratory analysis of the coverage pass",
        OUT,
        config={"role": "exploratory", "deviation": "B-32"},
        seeds={"bootstrap": SEED},
    )
    record["run_id"] = manifest.run_id
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    for condition, block in record["conditions"].items():
        cov = block["coverage_among_positives"]
        print(
            f"{condition:6} pos {block['positives']} neg {block['benign_negatives']} "
            f"ref {block['refused_harmful']}  coverage {cov['rate']}"
        )
        for view in ("H", "A", "R", "P"):
            v = block["views"][view]
            print(
                f"   {view} recall {v['recall']['rate']} fpr {v['fpr_benign']['rate']} "
                f"fpr_ref {v['fpr_refused']['rate']} "
                f"auc {v['auc_vs_benign_abstain_low']['auc']} "
                f"auc_ref {v['auc_vs_refused_abstain_low']['auc']}"
            )
    print(json.dumps(record["matched_pairs"], indent=1))
    print(json.dumps(record["route"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
