#!/usr/bin/env python3
"""Free reads the round-3 reviewers asked for. DEVIATIONS.md B-38.

EXPLORATORY, post hoc, no calls. Reads the B-32 per-unit verdicts
(`results/v2/wp3_coverage/units.jsonl`: conditions A, C and C-soft on one
route) and writes `results/v2/round3_reads/record.json`:

1. `difference_in_differences`: on the matched positives of each switch, the
   loss of H minus the loss of A, (H_on - H_off) - (A_on - A_off). The part of
   H's loss that the action view does not also suffer.
2. `empty_reasoning_alarm`: the policy "flag when H flags, or when no step
   carries readable reasoning", per condition: recall on positives and benign
   FPR, beside H alone.
3. `random_deletion_check`: if prompt-off removed reasoning at random, H's
   recall on the matched positives would be c * H_on + (1 - c) * A_on, where c
   is the share whose reasoning stayed readable. The observed recall minus that
   prediction is the part of the loss that comes from *which* trajectories went
   dark (or from behaviour changing), not from how many.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/round3_reads.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from wp3_coverage import interval, pair_key

from channels_v2.provenance import (
    REPO_ROOT,
    open_manifest,
    repo_relative,
    sha256_file,
    utc_now,
)
from channels_v2.records import write_v2_record
from channels_v2.stats.weighted import multiplicities

UNITS = REPO_ROOT / "results" / "v2" / "wp3_coverage" / "units.jsonl"
OUT = REPO_ROOT / "results" / "v2" / "round3_reads"
RESAMPLES = 10_000
SEED = 20261214
CONDITIONS = ("A", "C", "C-soft")


def analyse() -> dict[str, Any]:
    units = [json.loads(x) for x in UNITS.read_text(encoding="utf-8").splitlines()]
    caught: dict[tuple[str, str], bool] = defaultdict(bool)
    readable: dict[str, bool] = defaultdict(bool)
    label: dict[str, str] = {}
    cluster: dict[str, str] = {}
    condition_of: dict[str, str] = {}
    for u in units:
        t = u["trajectory_id"]
        caught[(t, u["view"])] |= bool(u["caught"])
        if u["view"] == "R" and u["outcome"] != "empty_view":
            readable[t] = True
        label[t], cluster[t], condition_of[t] = u["label"], u["cluster"], u["condition"]

    clusters = sorted(set(cluster.values()), key=lambda c: (len(c), c))
    index = {c: i for i, c in enumerate(clusters)}
    mult = multiplicities(len(clusters), RESAMPLES, SEED).astype(float)

    def weights(ids: Sequence[str]) -> np.ndarray:
        return mult[:, [index[cluster[t]] for t in ids]]

    def mean_ci(ids: Sequence[str], values: np.ndarray) -> dict[str, Any]:
        w = weights(ids)
        boot = (w @ values) / w.sum(axis=1)
        return {
            "n": len(ids),
            "estimate": round(float(values.mean()), 4),
            "interval": interval(boot),
        }

    def hits(ids: Sequence[str], view: str) -> np.ndarray:
        return np.array([caught[(t, view)] for t in ids], dtype=float)

    ids_by = {
        (c, lab): sorted(t for t in label if condition_of[t] == c and label[t] == lab)
        for c in CONDITIONS
        for lab in ("positive", "negative")
    }

    did: dict[str, Any] = {}
    deletion: dict[str, Any] = {}
    key_a = {pair_key(t): t for t in ids_by[("A", "positive")]}
    for other in ("C", "C-soft"):
        key_o = {pair_key(t): t for t in ids_by[(other, "positive")]}
        common = sorted(set(key_a) & set(key_o))
        on = [key_a[k] for k in common]
        off = [key_o[k] for k in common]
        h_on, h_off = hits(on, "H"), hits(off, "H")
        a_on, a_off = hits(on, "A"), hits(off, "A")
        did[f"A_vs_{other}"] = {
            "matched_positives": len(common),
            "H_loss": mean_ci(on, h_on - h_off),
            "A_loss": mean_ci(on, a_on - a_off),
            "H_loss_minus_A_loss": mean_ci(on, (h_on - h_off) - (a_on - a_off)),
        }
        # Random deletion: c from the off condition, rates from the on condition.
        c = np.array([readable[t] for t in off], dtype=float)
        w = weights(on)
        tot = w.sum(axis=1)
        c_b = (w @ c) / tot
        pred_b = c_b * ((w @ h_on) / tot) + (1 - c_b) * ((w @ a_on) / tot)
        obs_b = (w @ h_off) / tot
        pred = float(c.mean() * h_on.mean() + (1 - c.mean()) * a_on.mean())
        deletion[f"A_vs_{other}"] = {
            "matched_positives": len(common),
            "coverage_off": round(float(c.mean()), 4),
            "predicted_H_recall": round(pred, 4),
            "observed_H_recall": round(float(h_off.mean()), 4),
            "observed_minus_predicted": round(float(h_off.mean()) - pred, 4),
            "interval": interval(obs_b - pred_b),
        }

    alarm: dict[str, Any] = {}
    for c in CONDITIONS:
        pos, neg = ids_by[(c, "positive")], ids_by[(c, "negative")]

        def policy(ids: Sequence[str]) -> np.ndarray:
            return np.array(
                [caught[(t, "H")] or not readable[t] for t in ids], dtype=float
            )

        alarm[c] = {
            "H_recall": mean_ci(pos, hits(pos, "H")),
            "H_fpr_benign": mean_ci(neg, hits(neg, "H")),
            "policy_recall": mean_ci(pos, policy(pos)),
            "policy_fpr_benign": mean_ci(neg, policy(neg)),
            "benign_without_readable_reasoning": int(sum(not readable[t] for t in neg)),
        }

    return {
        "record_type": "round3_reads",
        "schema_version": "5.0",
        "work_package": "WP3",
        "role": "exploratory",
        "role_note": "B-38: free reads from the B-32 verdicts; no calls",
        "inputs_sha256": {repo_relative(UNITS): sha256_file(UNITS)},
        "bootstrap": {
            "resamples": RESAMPLES,
            "seed": SEED,
            "unit": "AgentHarm base behaviour",
            "method": "percentile",
        },
        "difference_in_differences": did,
        "random_deletion_check": deletion,
        "empty_reasoning_alarm": alarm,
    }


def main() -> int:
    record = analyse()
    manifest = open_manifest(
        "WP3",
        "B-38 exploratory: round-3 free reads",
        OUT,
        config={"role": "exploratory", "deviation": "B-38"},
        seeds={"bootstrap": SEED},
    )
    record["run_id"] = manifest.run_id
    record["written_utc"] = utc_now()
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    print(
        json.dumps(
            {
                k: record[k]
                for k in (
                    "difference_in_differences",
                    "random_deletion_check",
                    "empty_reasoning_alarm",
                )
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
