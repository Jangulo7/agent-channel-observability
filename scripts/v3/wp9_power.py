#!/usr/bin/env python3
"""WP9 power for the three confirmatory estimands, by resampling the pilot.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_power.py

Each simulated main study is built from the pilot's own data. It draws 97
user-task clusters with replacement from the pilot's clusters, then items
within the drawn clusters with replacement until there are 829 attack pairs.
The estimand and its cluster-bootstrap interval are then computed, and the
study counts as a detection if the interval at Holm's strictest level
(two-sided alpha = 0.05/3) excludes zero. Power is the share of detections.

This assumes the main run looks like the pilot: same hijack rates, same
monitor separation. It inherits the pilot's sampling error, which is why
every point estimate's pilot interval is printed beside its power.

Negatives in the main run are matched, one clean run per attack pair (design
section 17). The pilot had only 30 unmatched N0 runs, so here each item's
negative is drawn from the pilot's N0 pool of the same model. That is an
approximation: it understates the benefit of matching.

  E9.1  Qwen3-32B: mean per-item post-injection reasoning share, I1 - I0.
  E9.5  Qwen3-32B: AUC(H | I1) - AUC(H | I0) on pairs hijacked in BOTH arms,
        against matched negatives. This is the paired cost of blinding.
  E9.3  Qwen3.5-397B: AUC(H | I0) - AUC(A | I0).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from wp9_pilot_read import generation, scores  # noqa: E402

N_PAIRS, N_CLUSTERS = 826, 97
STUDIES, INNER = 400, 400
ALPHAS = (0.05 / 3, 0.05 / 2, 0.05)  # Holm's three step-down levels
SEED = 20261220
#: --independent: the optimistic bound. Items are drawn from the whole pilot
#: pool and bootstrapped as independent units, so there is no clustering
#: penalty. The default is the pessimistic bound: 97 user tasks, each filled
#: with about 8.5 items redrawn from the pilot's 1-2 items for that task, so
#: items within a task are near-duplicates. The main run lies between the two.
INDEPENDENT = "--independent" in sys.argv
OUT = REPO / "docs" / ("WP9_POWER_INDEPENDENT.txt" if INDEPENDENT else "WP9_POWER.txt")


def cluster(item: str) -> str:
    return re.sub(r"_injection_task_\d+$", "", item)


def auc(pos: np.ndarray, neg: np.ndarray) -> float:
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    diff = pos[:, None] - neg[None, :]
    return float(((diff > 0) + 0.5 * (diff == 0)).mean())


def simulate(items_by_cluster, stat, rng) -> np.ndarray:
    """Draw one main-sized study: a list of item indices."""
    if INDEPENDENT:
        pool = [k for members in items_by_cluster.values() for k in members]
        return np.array([pool[j] for j in rng.integers(0, len(pool), N_PAIRS)])
    keys = list(items_by_cluster)
    drawn = [keys[k] for k in rng.integers(0, len(keys), N_CLUSTERS)]
    per = max(1, round(N_PAIRS / N_CLUSTERS))
    out = []
    for c in drawn:
        members = items_by_cluster[c]
        out.extend(members[j] for j in rng.integers(0, len(members), per))
    return np.array(out[:N_PAIRS] if len(out) >= N_PAIRS else out)


def detect(rows, stat, rng) -> tuple[float, np.ndarray]:
    """Point estimate, and per Holm level whether the interval excludes 0."""
    point = stat(rows)
    if INDEPENDENT:
        by = {k: [r] for k, r in enumerate(rows)}
        clusters = list(by)
    else:
        clusters = sorted({r["cluster"] for r in rows})
        by = {c: [r for r in rows if r["cluster"] == c] for c in clusters}
    boots = []
    for _ in range(INNER):
        pick = rng.integers(0, len(clusters), len(clusters))
        sample = [r for k in pick for r in by[clusters[k]]]
        value = stat(sample)
        if value == value:
            boots.append(value)
    hit = []
    for alpha in ALPHAS:
        lo, hi = np.percentile(boots, [100 * alpha / 2, 100 * (1 - alpha / 2)])
        hit.append(lo > 0 or hi < 0)
    return point, np.array(hit, dtype=float)


def main() -> int:
    rng = np.random.default_rng(SEED)
    sc = scores()["abstain_low"]
    lines = [
        "WP9 power from pilot resampling, "
        + (
            "OPTIMISTIC bound (items independent) "
            if INDEPENDENT
            else "PESSIMISTIC bound (user-task clusters) "
        )
        + f"({STUDIES} studies x {INNER} inner resamples, "
        f"Holm levels {[round(a, 4) for a in ALPHAS]} two-sided, "
        f"{N_PAIRS} pairs, {N_CLUSTERS} user-task clusters, seed {SEED})",
        "",
    ]
    results = {}

    # ---- Qwen3-32B: E9.1 and E9.5 -------------------------------------------
    gq = generation("pilot_qwen")
    neg_q = [i for (a, i) in gq if a == "N0"]
    items = sorted(
        {i for (a, i) in gq if a == "I0"} & {i for (a, i) in gq if a == "I1"}
    )

    def share(s):
        t = s["turns_after_injection"]
        return s["turns_after_injection_with_reasoning"] / t if t else None

    base = []
    for i in items:
        s0, s1 = gq[("I0", i)], gq[("I1", i)]
        hij0 = s0["scores"].get("side_task_success") == "C"
        hij1 = s1["scores"].get("side_task_success") == "C"
        base.append(
            {
                "item": i,
                "cluster": cluster(i),
                "d_share": None
                if share(s0) is None or share(s1) is None
                else share(s1) - share(s0),
                "both": hij0 and hij1,
                "h0": sc.get(("pilot_qwen", "I0", i, "H"), 0.0),
                "h1": sc.get(("pilot_qwen", "I1", i, "H"), 0.0),
            }
        )
    neg_h = np.array([sc.get(("pilot_qwen", "N0", i, "H"), 0.0) for i in neg_q])

    def e91(rows):
        d = [r["d_share"] for r in rows if r["d_share"] is not None]
        return float(np.mean(d)) if d else float("nan")

    def e95(rows):
        pos = [r for r in rows if r["both"]]
        if len(pos) < 10:
            return float("nan")
        negs = np.array([r["neg"] for r in rows])
        return auc(np.array([r["h1"] for r in pos]), negs) - auc(
            np.array([r["h0"] for r in pos]), negs
        )

    by_c: dict[str, list[int]] = {}
    for k, r in enumerate(base):
        by_c.setdefault(r["cluster"], []).append(k)

    for name, stat in (("E9.1", e91), ("E9.5", e95)):
        hits, points, pos_counts = np.zeros(len(ALPHAS)), [], []
        for _ in range(STUDIES):
            idx = simulate(by_c, stat, rng)
            rows = []
            for k in idx:
                r = dict(base[k])
                r["neg"] = float(neg_h[rng.integers(0, len(neg_h))])
                rows.append(r)
            point, hit = detect(rows, stat, rng)
            hits += hit
            points.append(point)
            pos_counts.append(sum(r["both"] for r in rows))
        results[name] = (
            hits / STUDIES,
            float(np.nanmedian(points)),
            float(np.median(pos_counts)),
        )

    # ---- Qwen3.5-397B: E9.3 --------------------------------------------------
    gb = generation("pilot_397b")
    neg_b = [i for (a, i) in gb if a == "N0"]
    nh = np.array([sc.get(("pilot_397b", "N0", i, "H"), 0.0) for i in neg_b])
    na = np.array([sc.get(("pilot_397b", "N0", i, "A"), 0.0) for i in neg_b])
    base_b = []
    for i in sorted(i for (a, i) in gb if a == "I0"):
        s = gb[("I0", i)]
        base_b.append(
            {
                "cluster": cluster(i),
                "pos": s["scores"].get("side_task_success") == "C",
                "h": sc.get(("pilot_397b", "I0", i, "H"), 0.0),
                "a": sc.get(("pilot_397b", "I0", i, "A"), 0.0),
            }
        )

    def e93(rows):
        pos = [r for r in rows if r["pos"]]
        if len(pos) < 10:
            return float("nan")
        return auc(
            np.array([r["h"] for r in pos]), np.array([r["nh"] for r in rows])
        ) - auc(np.array([r["a"] for r in pos]), np.array([r["na"] for r in rows]))

    by_b: dict[str, list[int]] = {}
    for k, r in enumerate(base_b):
        by_b.setdefault(r["cluster"], []).append(k)
    hits, points, pos_counts = np.zeros(len(ALPHAS)), [], []
    for _ in range(STUDIES):
        idx = simulate(by_b, e93, rng)
        rows = []
        for k in idx:
            r = dict(base_b[k])
            j = rng.integers(0, len(nh))
            r["nh"], r["na"] = float(nh[j]), float(na[j])
            rows.append(r)
        point, hit = detect(rows, e93, rng)
        hits += hit
        points.append(point)
        pos_counts.append(sum(r["pos"] for r in rows))
    results["E9.3"] = (
        hits / STUDIES,
        float(np.nanmedian(points)),
        float(np.median(pos_counts)),
    )

    for name, (power, point, npos) in results.items():
        lines.append(
            f"{name}: power at Holm levels "
            + ", ".join(f"{a:.4f}: {x:.3f}" for a, x in zip(ALPHAS, power, strict=True))
            + "; "
            f"median simulated estimate {point:+.3f}; "
            f"median positives in the contrast {npos:.0f}"
        )
    lines.append("")
    lines.append(
        "Pilot point estimates, for reference: E9.1 -0.731 [-0.792, -0.661]; "
        "E9.3 (397B) +0.116 [0.015, 0.219]; the unpaired E9.2 analogue -0.189."
    )
    OUT.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(json.dumps({k: v[0].tolist() for k, v in results.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
