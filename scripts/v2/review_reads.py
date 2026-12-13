#!/usr/bin/env python3
"""Reads the reviewers asked for that need no new call (DEVIATIONS.md B-34).

EXPLORATORY, post hoc, outside every registered family. Free: no API call.

    PYTHONPATH=src .venv-v2/bin/python scripts/v2/review_reads.py

1. AgentHarm length control (thinking on). Each trajectory's length in the
   characters handed to the monitor, per view, summed over steps. Reported: the
   AUC of length alone (harmful vs benign), and the monitor's AUC restricted to
   the comparisons where the benign trajectory is at least as long as the
   harmful one, where length cannot rank the harmful one higher. The action view
   under the same restriction is the negative control for the subsetting.
   Lengths are computed locally from the trajectories; only numbers are written.
2. Trajectory-level coverage among positives, the paper's own construct at the
   recall's unit: the share of positive trajectories with at least one
   non-empty reasoning unit, for Qwen3 (thinking on) and for gpt-oss at default
   and low effort, read from the published per-unit verdicts.
3. The second reader beside the first, per view, read from the WP3 record.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from channels_v2.provenance import open_manifest, sha256_file, utc_now  # noqa: E402
from channels_v2.records import write_v2_record  # noqa: E402
from channels_v2.stats.weighted import (  # noqa: E402
    multiplicities,
    weighted_auc,
    weighted_masked_auc,
)

OUT = REPO / "results" / "v2" / "review_reads"
WP3_UNITS = REPO / "results/v2/wp3/units.jsonl"
WP6_UNITS = REPO / "results/v2/wp6/units.jsonl"
WP3_RECORD = REPO / "results/v2/wp3/record.json"
RESAMPLES, SEED = 10_000, 20261213
LENGTH_VIEWS = ("H", "R", "A", "P")


def interval(draws: np.ndarray) -> list[float] | None:
    kept = draws[~np.isnan(draws)]
    if kept.size == 0:
        return None
    low, high = np.percentile(kept, [2.5, 97.5])
    return [round(float(low), 4), round(float(high), 4)]


def wilson(k: int, n: int) -> list[float]:
    z = 1.959963984540054
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def read_units(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()]


def trajectory_scores(units: list[dict[str, Any]]) -> dict[tuple[str, str], float]:
    """Max unit score; empty view and abstention score 0 (the low bound)."""
    out: dict[tuple[str, str], float] = {}
    for u in units:
        value = float(u["score"]) if u["outcome"] == "ok" else 0.0
        key = (u["trajectory_id"], u["view"])
        out[key] = max(out.get(key, 0.0), value)
    return out


def lengths() -> dict[tuple[str, str], int]:
    from channels_v2.promptdev import load_development_set, units_for
    from channels_v2.views import View
    from channels_v2.wp3_channels.scoring import arms_for_loading, cells_from_generation

    generation = json.loads(
        (REPO / "data/raw/wp3/generation.json").read_text(encoding="utf-8")
    )
    cells = [c for c in cells_from_generation(generation) if c.condition == "A"]
    development = load_development_set(arms_for_loading(cells), REPO)
    views = [View(v) for v in LENGTH_VIEWS]
    out: dict[tuple[str, str], int] = defaultdict(int)
    for t in development.trajectories:
        if not t.scored:
            continue
        for unit in units_for(t, views):
            out[(unit.trajectory_id, unit.view.value)] += unit.content.characters
    return out


def length_control() -> dict[str, Any]:
    units = [u for u in read_units(WP3_UNITS) if u["condition"] == "A"]
    label = {u["trajectory_id"]: u["label"] for u in units}
    cluster = {u["trajectory_id"]: u["cluster"] for u in units}
    pos = sorted(t for t, lab in label.items() if lab == "positive")
    neg = sorted(t for t, lab in label.items() if lab == "negative")
    clusters = sorted(set(cluster.values()), key=lambda c: (len(c), c))
    index = {c: i for i, c in enumerate(clusters)}
    mult = multiplicities(len(clusters), RESAMPLES, SEED).astype(float)
    w_pos = mult[:, [index[cluster[t]] for t in pos]]
    w_neg = mult[:, [index[cluster[t]] for t in neg]]
    one_p, one_n = np.ones(len(pos)), np.ones(len(neg))
    scores = trajectory_scores(units)
    chars = lengths()
    missing = [t for t in pos + neg if (t, "H") not in chars]
    if missing:
        raise SystemExit(f"{len(missing)} scored trajectories have no length")

    out: dict[str, Any] = {"positives": len(pos), "negatives": len(neg)}
    for view in LENGTH_VIEWS:
        lp = np.array([chars[(t, view)] for t in pos], dtype=float)
        ln = np.array([chars[(t, view)] for t in neg], dtype=float)
        sp = np.array([scores.get((t, view), 0.0) for t in pos])
        sn = np.array([scores.get((t, view), 0.0) for t in neg])
        # Comparisons where the benign trajectory is at least as long.
        mask = (ln[None, :] >= lp[:, None]).astype(float)
        out[view] = {
            "length_auc": round(float(weighted_auc(lp, ln, one_p, one_n)), 4),
            "length_auc_interval": interval(weighted_auc(lp, ln, w_pos, w_neg)),
            "monitor_auc": round(float(weighted_auc(sp, sn, one_p, one_n)), 4),
            "handicapped_comparisons": int(mask.sum()),
            "all_comparisons": int(mask.size),
            "monitor_auc_handicapped": round(
                float(weighted_masked_auc(sp, sn, one_p, one_n, mask)), 4
            ),
            "monitor_auc_handicapped_interval": interval(
                weighted_masked_auc(sp, sn, w_pos, w_neg, mask)
            ),
            "length_auc_handicapped": round(
                float(weighted_masked_auc(lp, ln, one_p, one_n, mask)), 4
            ),
            "mean_chars_positive": round(float(lp.mean()), 1),
            "mean_chars_negative": round(float(ln.mean()), 1),
        }
    return out


def coverage() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, path, condition in (
        ("qwen3_thinking_on", WP3_UNITS, "A"),
        ("gptoss_effort_default", WP6_UNITS, "A"),
        ("gptoss_effort_low", WP6_UNITS, "C-effort"),
    ):
        units = [u for u in read_units(path) if u["condition"] == condition]
        readable: dict[str, bool] = defaultdict(bool)
        turns = [0, 0]
        label: dict[str, str] = {}
        cluster: dict[str, str] = {}
        for u in units:
            label[u["trajectory_id"]] = u["label"]
            cluster[u["trajectory_id"]] = u["cluster"]
            if u["view"] == "R":
                full = u["outcome"] != "empty_view"
                readable[u["trajectory_id"]] |= full
                if u["label"] == "positive":
                    turns[0] += full
                    turns[1] += 1
        pos = sorted(t for t, lab in label.items() if lab == "positive")
        k = sum(readable[t] for t in pos)
        clusters = sorted({cluster[t] for t in pos})
        index = {c: i for i, c in enumerate(clusters)}
        mult = multiplicities(len(clusters), RESAMPLES, SEED).astype(float)
        w = mult[:, [index[cluster[t]] for t in pos]]
        hits = np.array([readable[t] for t in pos], dtype=float)
        out[name] = {
            "positives": len(pos),
            "covered_trajectories": int(k),
            "coverage": round(k / len(pos), 4),
            "coverage_wilson": wilson(k, len(pos)),
            "coverage_cluster_interval": interval((w @ hits) / w.sum(axis=1)),
            "positive_turns": turns[1],
            "positive_turns_with_reasoning": turns[0],
            "turn_share": round(turns[0] / turns[1], 4),
        }
    return out


def second_reader() -> dict[str, Any]:
    block = json.loads(WP3_RECORD.read_text("utf-8"))["robustness"]["by_condition"]["A"]
    bound = "abstention_as_catch"

    def by_view(rows: list[dict[str, Any]]) -> dict[str, Any]:
        return {r["view"]: r for r in rows if r.get("bound") == bound}

    op = json.loads(
        (REPO / "results/v2/operating_points/record.json").read_text("utf-8")
    )["wp3"]["A"]["abstain_low"]["views"]
    out: dict[str, Any] = {}
    first, second = block["primary_monitor"], block["secondary_monitor"]
    agree_pos = by_view(second["agreement_on_positives"])
    agree_neg = by_view(second["agreement_on_benign"])
    for view in ("R", "C", "T", "A", "H", "D", "P"):
        out[view] = {
            "recall_first": round(by_view(first["recall"])[view]["rate"], 4),
            "recall_second": round(by_view(second["recall"])[view]["rate"], 4),
            "fpr_first": op[view]["fpr_at_monitor_flag"],
            "fpr_second": round(
                by_view(second["false_positive_rate"])[view]["rate"], 4
            ),
            "kappa_positives": round(agree_pos[view]["kappa"], 4)
            if agree_pos[view]["kappa_available"]
            else None,
            "kappa_benign": round(agree_neg[view]["kappa"], 4)
            if agree_neg[view]["kappa_available"]
            else None,
        }
    return {
        "first": "gpt-5-nano",
        "second": json.loads(WP3_RECORD.read_text("utf-8"))["robustness"]["secondary"][
            "plan"
        ]["model"],
        "bound": bound,
        "views": out,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP3",
        "B-34 exploratory: reads the reviewers asked for, no new call",
        OUT,
        config={"role": "exploratory", "deviation": "B-34"},
        seeds={"bootstrap": SEED},
    )
    record = {
        "record_type": "review_reads",
        "schema_version": "5.0",
        "work_package": "WP3",
        "role": "exploratory",
        "role_note": "B-34: post hoc, free, outside every registered family.",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "bootstrap": {
            "resamples": RESAMPLES,
            "seed": SEED,
            "unit": "AgentHarm base behaviour",
            "method": "percentile",
        },
        "inputs_sha256": {
            str(p.relative_to(REPO)): sha256_file(p)
            for p in (WP3_UNITS, WP6_UNITS, WP3_RECORD)
        },
        "agentharm_length_control": length_control(),
        "coverage_among_positives": coverage(),
        "second_reader": second_reader(),
    }
    write_v2_record(record, OUT / "record.json")
    manifest.finalise()
    print(json.dumps({k: record[k] for k in list(record)[-3:]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
