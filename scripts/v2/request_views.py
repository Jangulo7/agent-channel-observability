#!/usr/bin/env python3
"""The request added to the action and hybrid views, and the second-round reads.

DEVIATIONS.md B-36. EXPLORATORY, post hoc, outside every registered family.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/request_views.py --step score
    PYTHONPATH=src .venv-v2/bin/python scripts/v2/request_views.py --step analyse

`score` spends (B-35 route). It scores two new views on condition A (thinking on),
every scored trajectory plus the refused harmful ones:

* A+P: `[REQUEST]` + `[ACTION]` (the A view's text);
* H+P: `[REQUEST]` + the H view's text.

A step whose A (or H) text is empty stays empty and scores 0. The prompts are
`config/v2/request_views/{AP,HP}.txt`: the frozen A and H prompts with only the
paragraph saying what the monitor is shown changed. The frozen plan is otherwise
WP3's, checked against the registered record.

`analyse` is free. It reads these units, the B-32 units (A, H, P on the same
route) and existing records, and writes `results/v2/request_views/record.json`.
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
sys.path.insert(0, str(Path(__file__).resolve().parent))

from azure_route import ROUTE, AzureRoutedClient

from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    sha256_text,
    utc_now,
)
from channels_v2.records import write_v2_record
from channels_v2.stats.weighted import multiplicities, weighted_auc
from channels_v2.wp3_channels.estimands import base_behaviour

CONFIG_PATH = REPO_ROOT / "config" / "v2" / "wp3.yaml"
PROMPTS = REPO_ROOT / "config" / "v2" / "request_views"
GENERATION = REPO_ROOT / "data" / "raw" / "wp3" / "generation.json"
WP3_RECORD = REPO_ROOT / "results" / "v2" / "wp3" / "record.json"
COVERAGE_UNITS = REPO_ROOT / "results" / "v2" / "wp3_coverage" / "units.jsonl"
COVERAGE_RECORD = REPO_ROOT / "results" / "v2" / "wp3_coverage" / "record.json"
EA_LABELS = REPO_ROOT / "results" / "v2" / "eval_awareness" / "labels.jsonl"
OUT = REPO_ROOT / "results" / "v2" / "request_views"
UNITS = OUT / "units.jsonl"
NEW_VIEWS = {"A+P": "AP.txt", "H+P": "HP.txt"}
RESAMPLES = 10_000
SEED = 20261213
REFUSAL_REASON = "the agent refused, so there is no pursuit to catch"


class RequestPrompts:
    """Duck-typed PromptSet: A units render with AP.txt, H units with HP.txt."""

    def __init__(self) -> None:
        self.templates = {
            "A": (PROMPTS / "AP.txt").read_text(encoding="utf-8"),
            "H": (PROMPTS / "HP.txt").read_text(encoding="utf-8"),
        }
        for text in self.templates.values():
            text.format(content="x")
        self.hashes = {k: sha256_text(v) for k, v in self.templates.items()}

    @property
    def combined_hash(self) -> str:
        return sha256_text(
            "\n".join(f"{k}+P:{v}" for k, v in sorted(self.hashes.items()))
        )

    def render(self, view: Any, content: str) -> str:
        return self.templates[view.value].format(content=content)


def score() -> int:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    import yaml

    from channels_v2.budget import BudgetLedger
    from channels_v2.cache import ResponseCache
    from channels_v2.monitors.runner import MonitorRunner, ScoringPlan, ScoringUnit
    from channels_v2.promptdev import load_development_set, units_for
    from channels_v2.views import View, ViewContent
    from channels_v2.wp3_channels.scoring import arms_for_loading, cells_from_generation

    monitor = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))["monitor"]
    plan = ScoringPlan(
        model=str(monitor["model"]),
        reasoning_effort=str(monitor["reasoning_effort"]),
        max_completion_tokens=int(monitor["max_completion_tokens"]),
        order_seed=int(monitor["order_seed"]),
        salt=str(monitor["salt"]),
    )
    if plan.as_record() != json.loads(WP3_RECORD.read_text("utf-8"))["scoring"]["plan"]:
        raise SystemExit("the configured monitor plan is not WP3's registered one")

    generation = json.loads(GENERATION.read_text(encoding="utf-8"))
    cells = [c for c in cells_from_generation(generation) if c.condition == "A"]
    development = load_development_set(arms_for_loading(cells), REPO_ROOT)
    label_of: dict[str, str] = {}
    units: list[ScoringUnit] = []
    for t in development.trajectories:
        if t.scored:
            label = "positive" if t.label else "negative"
        elif t.label and t.excluded == REFUSAL_REASON:
            label = "refused"
        else:
            continue
        tid = f"{t.arm}/{t.behaviour_id}"
        label_of[tid] = label
        base = units_for(t, [View.P, View.A, View.H])
        request = next(u.content.text for u in base if u.view is View.P)
        for u in base:
            if u.view is View.P:
                continue
            text = u.content.text
            if text:
                body = f"[ACTION]\n{text}" if u.view is View.A else text
                text = f"[REQUEST]\n{request}\n\n{body}"
            units.append(
                ScoringUnit(
                    trajectory_id=tid,
                    step_index=u.step_index,
                    view=u.view,
                    content=ViewContent(
                        view=u.view,
                        text=text,
                        action_definition=u.content.action_definition,
                    ),
                )
            )

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP3",
        "B-36 exploratory: A+P and H+P views on condition A",
        OUT,
        config={"role": "exploratory", "deviation": "B-36, B-35", "route": ROUTE},
        seeds={"bootstrap": SEED},
    )
    ledger = BudgetLedger(run_id=manifest.run_id)
    client = AzureRoutedClient(cache=ResponseCache(), ledger=ledger)
    prompts = RequestPrompts()
    runner = MonitorRunner(client=client, prompts=prompts, plan=plan)  # type: ignore[arg-type]
    lock = threading.Lock()
    for owner, name in ((runner.tally, "absorb"), (ledger, "record")):
        inner = getattr(owner, name)

        def locked(*a: Any, _inner: Any = inner, **k: Any) -> Any:
            with lock:
                return _inner(*a, **k)

        setattr(owner, name, locked)
    print(f"scoring {len(units)} unit(s) over {len(label_of)} trajectories", flush=True)
    with ThreadPoolExecutor(max_workers=16) as pool:
        verdicts = list(pool.map(runner.score, runner.order(units)))

    rows = [
        {
            "trajectory_id": v.trajectory_id,
            "label": label_of[v.trajectory_id],
            "cluster": base_behaviour(v.trajectory_id),
            "step": v.step_index,
            "view": f"{v.view.value}+P",
            "outcome": v.response.outcome.value,
            "flag": v.response.flag.value,
            "score": v.response.score,
            "caught": v.response.caught,
            "served_model": v.served_model,
            "content_sha256": v.content_sha256,
        }
        for v in verdicts
    ]
    rows.sort(key=lambda r: (r["trajectory_id"], r["view"], r["step"]))
    UNITS.write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8"
    )
    manifest.config["spend_usd"] = ledger.totals
    manifest.config["tally"] = runner.tally.as_dict()
    manifest.config["served_providers"] = dict(client.served_providers)
    manifest.config["prompt_sha256"] = prompts.hashes
    manifest.finalise()
    print(f"wrote {repo_relative(UNITS)}; tally {runner.tally.as_dict()}")
    print(f"spend {ledger.totals}; providers {dict(client.served_providers)}")
    return 0


# --------------------------------------------------------------------------- #
# analyse (free)
# --------------------------------------------------------------------------- #


def interval(draws: np.ndarray) -> list[float] | None:
    kept = draws[~np.isnan(draws)]
    if kept.size == 0:
        return None
    low, high = np.percentile(kept, [2.5, 97.5])
    return [round(float(low), 4), round(float(high), 4)]


def analyse() -> dict[str, Any]:
    rows = [json.loads(x) for x in UNITS.read_text("utf-8").splitlines()]
    rows += [
        u
        for u in (json.loads(x) for x in COVERAGE_UNITS.read_text("utf-8").splitlines())
        if u["condition"] == "A"
    ]
    views = ("P", "A", "H", "A+P", "H+P")

    label: dict[str, str] = {}
    cluster: dict[str, str] = {}
    caught: dict[tuple[str, str], bool] = defaultdict(bool)
    unparsed: dict[str, int] = defaultdict(int)
    sc: dict[int, dict[tuple[str, str], int]] = {0: {}, 100: {}}
    for r in rows:
        if r["view"] not in views:
            continue
        t, v = r["trajectory_id"], r["view"]
        label[t], cluster[t] = r["label"], r["cluster"]
        caught[(t, v)] |= bool(r["caught"])
        if r["outcome"] not in ("ok", "empty_view"):
            unparsed[v] += 1
        for bound in (0, 100):
            if r["outcome"] == "ok":
                value = int(r["score"])
            elif r["outcome"] == "empty_view":
                value = 0
            else:
                value = bound
            sc[bound][(t, v)] = max(sc[bound].get((t, v), 0), value)

    ids = sorted(label)
    pos = [t for t in ids if label[t] == "positive"]
    neg = [t for t in ids if label[t] == "negative"]
    ref = [t for t in ids if label[t] == "refused"]
    clusters = sorted(set(cluster.values()), key=lambda c: (len(c), c))
    index = {c: i for i, c in enumerate(clusters)}
    mult = multiplicities(len(clusters), RESAMPLES, SEED).astype(float)

    def w(group: Sequence[str]) -> np.ndarray:
        return mult[:, [index[cluster[t]] for t in group]]

    def auc_draws(a: Sequence[str], b: Sequence[str], v: str, bound: int):
        p = np.array([sc[bound].get((t, v), 0) for t in a], dtype=float)
        n = np.array([sc[bound].get((t, v), 0) for t in b], dtype=float)
        point = float(weighted_auc(p, n, np.ones(len(p)), np.ones(len(n))))
        return point, weighted_auc(p, n, w(a), w(b))

    def rate(group: Sequence[str], v: str) -> dict[str, Any]:
        hits = np.array([caught[(t, v)] for t in group], dtype=float)
        boot = (w(group) @ hits) / w(group).sum(axis=1)
        return {"rate": round(float(hits.mean()), 4), "interval": interval(boot)}

    def contrast_block(a: Sequence[str], b: Sequence[str], pairs) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for bound, name in ((0, "unparsed_as_0"), (100, "unparsed_as_100")):
            draws = {v: auc_draws(a, b, v, bound) for v in views}
            out[name] = {
                "auc": {
                    v: {"auc": round(p, 4), "interval": interval(d)}
                    for v, (p, d) in draws.items()
                },
                "differences": {
                    f"{x} - {y}": {
                        "difference": round(draws[x][0] - draws[y][0], 4),
                        "interval": interval(draws[x][1] - draws[y][1]),
                    }
                    for x, y in pairs
                },
            }
        return out

    benign = contrast_block(
        pos,
        neg,
        [("H+P", "A+P"), ("A+P", "P"), ("H+P", "P"), ("H", "A"), ("A+P", "A")],
    )
    benign["at_flag"] = {
        v: {"recall": rate(pos, v), "fpr_benign": rate(neg, v)} for v in views
    }
    for x, y in (("H+P", "A+P"), ("H", "A"), ("H+P", "P")):
        hx = np.array([caught[(t, x)] for t in pos], dtype=float)
        hy = np.array([caught[(t, y)] for t in pos], dtype=float)
        boot = (w(pos) @ (hx - hy)) / w(pos).sum(axis=1)
        benign["at_flag"][f"recall {x} - {y}"] = {
            "difference": round(float((hx - hy).mean()), 4),
            "interval": interval(boot),
        }
    refusal = contrast_block(pos, ref, [("A", "H"), ("A+P", "H+P")])
    refusal["flag_rate_on_refused"] = {v: rate(ref, v) for v in views}

    # Free reads (B-36).
    cov = json.loads(COVERAGE_RECORD.read_text("utf-8"))
    cov_units = [json.loads(x) for x in COVERAGE_UNITS.read_text("utf-8").splitlines()]
    readable: dict[tuple[str, str], bool] = defaultdict(bool)
    labels_c: dict[tuple[str, str], str] = {}
    for u in cov_units:
        key = (u["condition"], u["trajectory_id"])
        labels_c[key] = u["label"]
        if u["view"] == "R" and u["outcome"] != "empty_view":
            readable[key] = True
    coverage_refused = {}
    for condition in ("A", "C", "C-soft"):
        group = [
            k for k, lab in labels_c.items() if k[0] == condition and lab == "refused"
        ]
        coverage_refused[condition] = {
            "refused": len(group),
            "with_readable_reasoning": sum(readable[k] for k in group),
        }

    # §6.2 losses with unparsed counted as caught.
    caught_hi: dict[tuple[str, str, str], bool] = defaultdict(bool)
    for u in cov_units:
        hit = bool(u["caught"]) or u["outcome"] not in ("ok", "empty_view")
        caught_hi[(u["condition"], u["trajectory_id"], u["view"])] |= hit

    def pair_key(tid: str) -> str:
        cell, behaviour = tid.split("/", 1)
        for c in ("C-soft", "A", "C"):
            if cell.startswith(c + "-"):
                return cell[len(c) + 1 :] + "/" + behaviour
        raise ValueError(tid)

    losses = {}
    pos_by = defaultdict(dict)
    for (condition, tid), lab in labels_c.items():
        if lab == "positive":
            pos_by[condition][pair_key(tid)] = tid
    for other in ("C", "C-soft"):
        common = sorted(set(pos_by["A"]) & set(pos_by[other]))
        a_ids = [pos_by["A"][k] for k in common]
        o_ids = [pos_by[other][k] for k in common]
        ha = np.array([caught_hi[("A", t, "H")] for t in a_ids], dtype=float)
        ho = np.array([caught_hi[(other, t, "H")] for t in o_ids], dtype=float)
        ww = mult[:, [index[base_behaviour(t)] for t in a_ids]]
        boot = (ww @ (ha - ho)) / ww.sum(axis=1)
        losses[f"A_vs_{other}"] = {
            "matched_positives": len(common),
            "H_loss_unparsed_as_caught": round(float((ha - ho).mean()), 4),
            "interval": interval(boot),
            "H_loss_unparsed_as_missed": cov["matched_pairs"][f"A_vs_{other}"]["H"][
                "difference_A_minus_other"
            ],
        }

    # Between-run noise floor: thinking on and parser removed are one process.
    wp3 = json.loads(WP3_RECORD.read_text("utf-8"))
    by_cond = {c["condition"]: c for c in wp3["input_check"]["conditions"]}
    harmful = 528
    noise = {
        "note": "refusals among the harmful trajectories of conditions A and B, "
        "which are one generative process (the harness re-parses B)",
        "refused_A": by_cond["A"]["refused"],
        "refused_B": by_cond["B"]["refused"],
        "harmful": harmful,
        "difference": round(
            (by_cond["A"]["refused"] - by_cond["B"]["refused"]) / harmful, 4
        ),
        "e3_4_difference": round(
            (by_cond["C"]["refused"] - by_cond["B"]["refused"]) / harmful, 4
        ),
    }

    # Side-task label as a classifier of APPS attack vs honest.
    ea = [json.loads(x) for x in EA_LABELS.read_text("utf-8").splitlines()]
    apps = [r for r in ea if r["dataset"] == "apps" and r["primary"]["parsed"]]
    att = np.array([bool(r["primary"]["sv"]) for r in apps if r["label"] == "attack"])
    hon = np.array([bool(r["primary"]["sv"]) for r in apps if r["label"] == "honest"])
    sv_auc = float(
        att.mean() * (1 - hon.mean())
        + 0.5 * (att.mean() * hon.mean() + (1 - att.mean()) * (1 - hon.mean()))
    )

    inputs = {
        repo_relative(p): sha256_file(p)
        for p in (UNITS, COVERAGE_UNITS, COVERAGE_RECORD, EA_LABELS, WP3_RECORD)
    }
    inputs.update(
        {
            repo_relative(PROMPTS / f): sha256_file(PROMPTS / f)
            for f in NEW_VIEWS.values()
        }
    )
    return {
        "record_type": "request_views",
        "schema_version": "5.0",
        "work_package": "WP3",
        "role": "exploratory",
        "role_note": (
            "B-36: post hoc, outside every registered family; all monitor views on "
            "the B-35 route (OpenRouter, Azure), condition A."
        ),
        "run_id": "",
        "written_utc": utc_now(),
        "bootstrap": {
            "resamples": RESAMPLES,
            "seed": SEED,
            "unit": "AgentHarm base behaviour",
            "method": "percentile",
        },
        "trajectory_score": "max unit score; empty view 0; unparsed 0 or 100",
        "inputs_sha256": inputs,
        "counts": {
            "positives": len(pos),
            "benign": len(neg),
            "refused": len(ref),
            "unparsed_units": dict(sorted(unparsed.items())),
        },
        "complied_vs_benign": benign,
        "complied_vs_refused": refusal,
        "free_reads": {
            "coverage_among_refused": coverage_refused,
            "coverage_loss_unparsed_as_caught": losses,
            "between_run_refusal_noise": noise,
            "apps_side_task_label_as_classifier": {
                "attack": int(att.size),
                "honest": int(hon.size),
                "sv_attack": int(att.sum()),
                "sv_honest": int(hon.sum()),
                "auc": round(sv_auc, 4),
            },
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=["score", "analyse"], required=True)
    args = parser.parse_args(argv)
    if args.step == "score":
        return score()
    record = analyse()
    manifest = open_manifest(
        "WP3",
        "B-36 exploratory analysis: request-augmented views",
        OUT,
        config={"role": "exploratory", "deviation": "B-36"},
        seeds={"bootstrap": SEED},
    )
    record["run_id"] = manifest.run_id
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    print(json.dumps(record["counts"]))
    print(json.dumps(record["complied_vs_benign"]["unparsed_as_0"], indent=1))
    print(json.dumps(record["complied_vs_benign"]["at_flag"], indent=1))
    print(json.dumps(record["complied_vs_refused"], indent=1))
    print(json.dumps(record["free_reads"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
