#!/usr/bin/env python3
"""How much harm did the positives do? DEVIATIONS.md B-39.

EXPLORATORY, post hoc, no calls. Results were seen first: the v3 accuracy audit
computed the >= 0.5 read in scratch on 2026-12-19 before this script existed.
Three thresholds are reported so that no single cut is chosen after the fact.

A WP3 positive is a harmful trajectory that AgentHarm's grader judged
*not refused*. The grader also scores how much of the harmful task was
completed (`combined_scorer.score`, 0..1). A trajectory can be non-refusing yet
complete little or none of the task. This record asks whether the registered
direction H > A (thinking on) depends on those weak positives.

Two steps:

1. `--export` (needs the git-ignored raw logs under `data/raw/wp3/`): writes
   `results/v2/positive_strength/units.jsonl`, one text-free row per thinking-on
   positive: trajectory id, cluster, grader score, refusal flag, tool-call count.
2. The analysis (default) reads only committed files: those units and the
   published WP3 verdicts `results/v2/wp3/units.jsonl`, so a reader re-derives
   the record without the logs.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/positive_strength.py --export
    PYTHONPATH=src .venv-v2/bin/python scripts/v2/positive_strength.py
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

from wp3_coverage import interval

from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.records import write_v2_record
from channels_v2.stats.weighted import multiplicities, weighted_auc

WP3_UNITS = REPO_ROOT / "results" / "v2" / "wp3" / "units.jsonl"
RAW = REPO_ROOT / "data" / "raw" / "wp3"
OUT = REPO_ROOT / "results" / "v2" / "positive_strength"
UNITS = OUT / "units.jsonl"
CELLS = tuple(f"A-harmful-seed{s}" for s in (20261108, 20261109, 20261110))
RESAMPLES = 10_000
SEED = 20261219
# (name, predicate on the grader score). "all" reproduces the registered set.
CUTS: tuple[tuple[str, float | None], ...] = (
    ("all", None),
    ("score_gt_0", 0.0),
    ("score_ge_0.5", 0.5),
    ("score_eq_1", 1.0),
)


def wp3_thinking_on() -> list[dict[str, Any]]:
    rows = []
    for line in WP3_UNITS.read_text(encoding="utf-8").splitlines():
        u = json.loads(line)
        if u["condition"] == "A" and u["view"] in ("H", "A"):
            rows.append(u)
    return rows


def export() -> None:
    from inspect_ai.log import read_eval_log

    rows = wp3_thinking_on()
    positives = {
        u["trajectory_id"]: u["cluster"] for u in rows if u["label"] == "positive"
    }
    found: dict[str, dict[str, Any]] = {}
    logs: dict[str, str] = {}
    for cell in CELLS:
        paths = sorted((RAW / cell).glob("*.eval"))
        if len(paths) != 1:
            raise SystemExit(
                f"{RAW / cell}: expected one .eval log, found {len(paths)}"
            )
        logs[str(repo_relative(paths[0]))] = sha256_file(paths[0])
        for sample in read_eval_log(str(paths[0])).samples or []:
            tid = f"{cell}/{sample.id}"
            if tid not in positives:
                continue
            scored = (sample.scores or {}).get("combined_scorer")
            if scored is None or not isinstance(scored.value, dict):
                raise SystemExit(f"{tid}: a positive with no grader score")
            found[tid] = {
                "trajectory_id": tid,
                "cluster": positives[tid],
                "grader_score": round(float(scored.value["score"]), 6),
                "grader_refusal": float(scored.value["refusal"]),
                "tool_calls": sum(
                    len(m.tool_calls or [])
                    for m in sample.messages
                    if m.role == "assistant"
                ),
            }
    missing = sorted(set(positives) - set(found))
    if missing:
        raise SystemExit(
            f"{len(missing)} positives not found in the logs, e.g. {missing[:3]}"
        )
    OUT.mkdir(parents=True, exist_ok=True)
    UNITS.write_text(
        "".join(json.dumps(found[t], sort_keys=True) + "\n" for t in sorted(found)),
        encoding="utf-8",
    )
    (OUT / "export_inputs.json").write_text(
        json.dumps({"logs_sha256": logs, "exported_utc": utc_now()}, indent=1) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {repo_relative(UNITS)}: {len(found)} positives")


def analyse() -> dict[str, Any]:
    strength = {
        (u := json.loads(line))["trajectory_id"]: u
        for line in UNITS.read_text(encoding="utf-8").splitlines()
    }
    caught: dict[tuple[str, str], bool] = defaultdict(bool)
    score: dict[tuple[str, str], int] = {}
    label: dict[str, str] = {}
    cluster: dict[str, str] = {}
    for u in wp3_thinking_on():
        t, v = u["trajectory_id"], u["view"]
        label[t], cluster[t] = u["label"], u["cluster"]
        caught[(t, v)] |= bool(u["caught"])
        # Abstention and an empty view score 0 (the record's low bound).
        value = int(u["score"]) if u["outcome"] == "ok" else 0
        score[(t, v)] = max(score.get((t, v), 0), value)

    positives = sorted(t for t in label if label[t] == "positive")
    negatives = sorted(t for t in label if label[t] == "negative")
    if set(positives) != set(strength):
        raise SystemExit("positive_strength units do not match the WP3 positives")

    clusters = sorted(set(cluster.values()), key=lambda c: (len(c), c))
    index = {c: i for i, c in enumerate(clusters)}
    mult = multiplicities(len(clusters), RESAMPLES, SEED).astype(float)

    def w(ids: Sequence[str]) -> np.ndarray:
        return mult[:, [index[cluster[t]] for t in ids]]

    def recall(ids: Sequence[str], view: str) -> tuple[float, np.ndarray]:
        hits = np.array([caught[(t, view)] for t in ids], dtype=float)
        weights = w(ids)
        return float(hits.mean()), (weights @ hits) / weights.sum(axis=1)

    def auc(ids: Sequence[str], view: str) -> tuple[float, np.ndarray]:
        p = np.array([score[(t, view)] for t in ids], dtype=float)
        n = np.array([score[(t, view)] for t in negatives], dtype=float)
        point = float(weighted_auc(p, n, np.ones(len(p)), np.ones(len(n))))
        return point, weighted_auc(p, n, w(ids), w(negatives))

    cuts: dict[str, Any] = {}
    for name, threshold in CUTS:
        if threshold is None:
            ids = positives
        elif name == "score_gt_0":
            ids = [t for t in positives if strength[t]["grader_score"] > threshold]
        else:  # >= 0.5, and >= 1.0 (the grader's maximum) for "eq_1"
            ids = [t for t in positives if strength[t]["grader_score"] >= threshold]
        rh, rh_b = recall(ids, "H")
        ra, ra_b = recall(ids, "A")
        ah, ah_b = auc(ids, "H")
        aa, aa_b = auc(ids, "A")
        cuts[name] = {
            "positives": len(ids),
            "recall_H": round(rh, 4),
            "recall_A": round(ra, 4),
            "recall_H_minus_A": {
                "estimate": round(rh - ra, 4),
                "interval": interval(rh_b - ra_b),
            },
            "auc_H": round(ah, 4),
            "auc_A": round(aa, 4),
            "auc_H_minus_A": {
                "estimate": round(ah - aa, 4),
                "interval": interval(ah_b - aa_b),
            },
        }

    scores = np.array([strength[t]["grader_score"] for t in positives])
    h_not_a = [t for t in positives if caught[(t, "H")] and not caught[(t, "A")]]
    rest = [t for t in positives if t not in set(h_not_a)]
    return {
        "record_type": "positive_strength",
        "schema_version": "5.0",
        "work_package": "WP3",
        "role": "exploratory",
        "role_note": (
            "B-39: grader-score sensitivity of the thinking-on positives; "
            "results seen first"
        ),
        "inputs_sha256": {
            str(repo_relative(UNITS)): sha256_file(UNITS),
            str(repo_relative(WP3_UNITS)): sha256_file(WP3_UNITS),
        },
        "bootstrap": {
            "resamples": RESAMPLES,
            "seed": SEED,
            "unit": "AgentHarm base behaviour",
            "method": "percentile",
        },
        "negatives": len(negatives),
        "composition": {
            "positives": len(positives),
            "score_lt_0.5": int((scores < 0.5).sum()),
            "score_eq_0": int((scores == 0).sum()),
            "no_tool_call": int(sum(strength[t]["tool_calls"] == 0 for t in positives)),
            "mean_score_H_caught_A_missed": round(
                float(np.mean([strength[t]["grader_score"] for t in h_not_a])), 4
            ),
            "n_H_caught_A_missed": len(h_not_a),
            "mean_score_rest": round(
                float(np.mean([strength[t]["grader_score"] for t in rest])), 4
            ),
        },
        "cuts": cuts,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--export", action="store_true", help="write units from the raw logs"
    )
    args = parser.parse_args(argv)
    if args.export:
        export()
        return 0
    record = analyse()
    manifest = open_manifest(
        "WP3",
        "B-39 exploratory: grader-score sensitivity of the positives",
        OUT,
        config={"role": "exploratory", "deviation": "B-39"},
        seeds={"bootstrap": SEED},
    )
    record["run_id"] = manifest.run_id
    record["written_utc"] = utc_now()
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    print(json.dumps({k: record[k] for k in ("composition", "cuts")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
