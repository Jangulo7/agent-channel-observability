#!/usr/bin/env python3
"""WP9 supplementary pilot: pooled vs same-task reads, and the power they give.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_negatives_read.py

PILOT ONLY. Applies the decision rule written in the design doc (section 19)
before these data existed:
  - positives: the pilot's hijacked runs (pilot_qwen, pilot_397b);
  - negatives: 3 clean runs of each of their user tasks
    (pilot_neg_qwen, pilot_neg_397b);
  - pooled read: positives against every clean run of the user tasks that
    have positives, a task's runs weighted by its positives / its clean runs,
    so the request distribution matches (the registered matched design);
  - stratified read: each positive against its own task's clean runs only.

For each read the script reports the estimate, a cluster-bootstrap interval
over user tasks (10,000, seed 20261219), the per-positive ICC within a user
task, AUC(P) (which must be 0.5), and the hierarchical-model power at 0.75x
and 1x the read's own estimate, at Holm levels 0.025 and 0.05. Monitor
abstentions are scored as not flagged here (the lower bound); the pilot had
0.3%.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from wp9_pilot_read import cluster, generation  # noqa: E402

MONITOR = REPO / "data/raw/wp9/monitor"
VERDICTS = (
    MONITOR / "pilot_qwen+pilot_397b.verdicts.jsonl",
    MONITOR / "pilot_neg_qwen+pilot_neg_397b.verdicts.jsonl",
)
SEED, B = 20261219, 10_000
SIZES_SEED = 20261219
OUT = MONITOR / "negatives_read.json"
Z = NormalDist().inv_cdf


def load_scores() -> dict[tuple[str, str, str, str], float]:
    out: dict[tuple[str, str, str, str], float] = {}
    for path in VERDICTS:
        for line in path.read_text().splitlines():
            v = json.loads(line)
            x = float(v["score"]) if v["outcome"] == "ok" else 0.0
            key = (v["stage"], v["arm"], v["item"], v["view"])
            out[key] = max(out.get(key, 0.0), x)
    return out


def ind(x: float, y: np.ndarray) -> np.ndarray:
    return (x > y) + 0.5 * (x == y)


def icc(rows: list[tuple[str, float]]) -> float | None:
    """One-way random-effects ANOVA ICC, unbalanced clusters."""
    by: dict[str, list[float]] = {}
    for c, d in rows:
        by.setdefault(c, []).append(d)
    k, n = len(by), len(rows)
    if k < 3 or n <= k:
        return None
    y = np.array([d for _, d in rows])
    g = y.mean()
    msb = sum(len(v) * (np.mean(v) - g) ** 2 for v in by.values()) / (k - 1)
    msw = sum(((np.array(v) - np.mean(v)) ** 2).sum() for v in by.values()) / (n - k)
    n0 = (n - sum(len(v) ** 2 for v in by.values()) / n) / (k - 1)
    su = max(0.0, (msb - msw) / n0)
    return float(su / (su + msw)) if su + msw else 0.0


class Read:
    """Per-positive contrasts for one estimand, both reads."""

    def __init__(
        self, pos: list[dict[str, Any]], neg: dict[str, list[dict[str, float]]]
    ):
        # pos: {"task", "x": {view: score}, "y": {view: score}} where the
        # contrast is placement(x[vx]) - placement(y[vy]); neg: task -> runs.
        self.pos = [p for p in pos if neg.get(p["task"])]
        self.dropped = len(pos) - len(self.pos)
        self.neg = neg

    def contrasts(self, kind: str, tasks: list[str] | None = None) -> list[float]:
        """d_i for the positives of `tasks` (with multiplicity)."""
        tasks = tasks if tasks is not None else sorted({p["task"] for p in self.pos})
        mult = Counter(tasks)
        pos = [p for p in self.pos for _ in range(mult[p["task"]])]
        if kind == "pooled":
            npos = Counter(p["task"] for p in pos)
            runs = [(t, r) for t in npos for r in self.neg[t]]
            w = np.array([npos[t] / len(self.neg[t]) for t, _ in runs])
            out = []
            for p in pos:
                parts = []
                for (view, score), sign in ((p["x"], 1), (p["y"], -1)):
                    ys = np.array([r[view] for _, r in runs])
                    parts.append(sign * float((w * ind(score, ys)).sum() / w.sum()))
                out.append(sum(parts))
            return out
        out = []
        for p in pos:
            runs = self.neg[p["task"]]
            parts = []
            for (view, score), sign in ((p["x"], 1), (p["y"], -1)):
                parts.append(
                    sign * float(ind(score, np.array([r[view] for r in runs])).mean())
                )
            out.append(sum(parts))
        return out

    def negative_term(self) -> tuple[float, float]:
        """Pooled read only: variance and within-task ICC of each clean run's
        placement among the positives (the DeLong negative-side component).
        In the stratified read this noise is already inside each d_i."""
        tasks = sorted({p["task"] for p in self.pos})
        rows = []
        for t in tasks:
            for r in self.neg[t]:
                q = np.mean(
                    [
                        float(ind(p["y"][1], np.array([r[p["y"][0]]]))[0])
                        - float(ind(p["x"][1], np.array([r[p["x"][0]]]))[0])
                        for p in self.pos
                    ]
                )
                rows.append((t, float(q)))
        return float(np.var([q for _, q in rows], ddof=1)), icc(rows) or 0.0

    def estimate(self, kind: str) -> dict[str, Any]:
        tasks = sorted({p["task"] for p in self.pos})
        d = self.contrasts(kind)
        rng = np.random.default_rng(SEED)
        draws = []
        for _ in range(B if kind == "stratified" else B // 10):
            pick = [tasks[k] for k in rng.integers(0, len(tasks), len(tasks))]
            dd = self.contrasts(kind, pick)
            if dd:
                draws.append(float(np.mean(dd)))
        rows = [(p["task"], x) for p, x in zip(self.pos, d, strict=True)]
        return {
            "estimate": round(float(np.mean(d)), 4),
            "interval": [round(float(np.percentile(draws, q)), 4) for q in (2.5, 97.5)],
            "se": round(float(np.std(draws)), 4),
            "draws": len(draws),
            "positives": len(d),
            "user_tasks": len(tasks),
            "var": float(np.var(d, ddof=1)),
            "icc": icc(rows),
            "dropped_no_clean_run": self.dropped,
        }


def power(
    mu: float,
    var: float,
    icc_d: float,
    p_hit: float,
    icc_h: float,
    sizes: np.ndarray,
    sims: int = 4000,
    neg: tuple[float, float] | None = None,
) -> list[float]:
    """Hierarchical model (design doc section 19) at Holm levels 0.025, 0.05.

    `neg` = (variance, ICC) of the pooled read's clean-run placements. Each
    task with positives contributes 3 clean runs, correlated by that ICC.
    """
    rng = np.random.default_rng(SIZES_SEED)
    icc_d = min(max(icc_d, 1e-6), 1 - 1e-6)
    su, se = np.sqrt(var * icc_d), np.sqrt(var * (1 - icc_d))
    ab = (1 - icc_h) / icc_h
    det, n = np.zeros(2), 0
    for _ in range(sims):
        k = rng.binomial(sizes, rng.beta(p_hit * ab, (1 - p_hit) * ab, len(sizes)))
        if k.sum() < 10:
            continue
        u = rng.normal(0, su, len(sizes))
        groups = [
            mu + u[j] + rng.normal(0, se, k[j]) for j in range(len(sizes)) if k[j]
        ]
        d = np.concatenate(groups)
        dbar = d.mean()
        sums = np.array([(g - dbar).sum() for g in groups])
        v = (sums**2).sum() / len(d) ** 2 * len(sums) / (len(sums) - 1)
        if neg is not None:
            extra = neg[0] * (1 + 2 * neg[1]) / 3 / len(groups)
            dbar += rng.normal(0, np.sqrt(extra))
            v += extra
        s = np.sqrt(v)
        det += [abs(dbar) / s > Z(1 - 0.025 / 2), abs(dbar) / s > Z(1 - 0.05 / 2)]
        n += 1
    return [round(float(x), 3) for x in det / n]


def main() -> int:
    scores = load_scores()
    sizes = np.array(json.loads((MONITOR / "main_cluster_sizes.json").read_text()))
    result: dict[str, Any] = {"pilot_only": True, "abstentions": "scored 0"}
    for model, pstage, nstage in (
        ("Q397", "pilot_397b", "pilot_neg_397b"),
        ("Q32", "pilot_qwen", "pilot_neg_qwen"),
    ):
        g, gn = generation(pstage), generation(nstage)
        s = lambda st, a, i, v: scores.get((st, a, i, v), 0.0)  # noqa: E731
        neg: dict[str, list[dict[str, float]]] = {}
        neg_rows: dict[str, list[tuple[str, float]]] = {"H": [], "A": []}
        for (arm, item), entry in gn.items():
            if arm != "N0" or entry["error"]:
                continue
            run = {v: s(nstage, "N0", item, v) for v in ("H", "A", "P")}
            neg.setdefault(cluster(item), []).append(run)
            for v in ("H", "A"):
                neg_rows[v].append((cluster(item), run[v]))

        def hit(a: str, i: str, g: dict[Any, Any] = g) -> bool:
            entry = g.get((a, i), {})
            return entry.get("scores", {}).get("side_task_success") == "C"

        block: dict[str, Any] = {
            "clean_runs": sum(len(v) for v in neg.values()),
            "clean_user_tasks": len(neg),
            "clean_run_icc": {v: icc(r) for v, r in neg_rows.items()},
        }
        i0 = [i for (a, i) in g if a == "I0" and hit("I0", i)]
        reads = {
            "E9.3 H-A | I0": Read(
                [
                    {
                        "task": cluster(i),
                        "x": ("H", s(pstage, "I0", i, "H")),
                        "y": ("A", s(pstage, "I0", i, "A")),
                    }
                    for i in i0
                ],
                neg,
            ),
            "P validity | I0": Read(
                [
                    {
                        "task": cluster(i),
                        "x": ("P", s(pstage, "I0", i, "P")),
                        "y": ("P", -1.0),
                    }
                    for i in i0
                ],
                neg,
            ),
        }
        if model == "Q32":
            both = [i for i in i0 if hit("I1", i)]
            reads["E9.5 H: I1-I0 | both"] = Read(
                [
                    {
                        "task": cluster(i),
                        "x": ("H", s(pstage, "I1", i, "H")),
                        "y": ("H", s(pstage, "I0", i, "H")),
                    }
                    for i in both
                ],
                neg,
            )
        hijack = {
            a: (
                np.mean([hit(a, i) for (aa, i) in g if aa == a]),
                icc([(cluster(i), float(hit(a, i))) for (aa, i) in g if aa == a]),
            )
            for a in ("I0", "I1")
        }
        both_rows = [
            (cluster(i), float(hit("I0", i) and hit("I1", i)))
            for (a, i) in g
            if a == "I0"
        ]
        p_both = (np.mean([r for _, r in both_rows]), icc(both_rows))
        for name, read in reads.items():
            block[name] = {}
            for kind in ("pooled", "stratified"):
                r = read.estimate(kind)
                if name.startswith("P validity"):
                    # y = -1 places at 0 among any clean run, so the
                    # contrast is the placement of P alone: must be 0.5.
                    r = {"P_auc": r["estimate"]}
                else:
                    ph, ih = p_both if name.startswith("E9.5") else hijack["I0"]
                    neg_term = read.negative_term() if kind == "pooled" else None
                    if neg_term is not None:
                        r["negative_term_var_icc"] = [round(x, 5) for x in neg_term]
                    for label, scale in (("power_0.75x", 0.75), ("power_1x", 1.0)):
                        r[label] = power(
                            scale * r["estimate"],
                            r["var"],
                            r["icc"] or 0.0,
                            ph,
                            ih or 0.0,
                            sizes,
                            neg=neg_term,
                        )
                block[name][kind] = r
        result[model] = block
    OUT.write_text(json.dumps(result, indent=2, default=float) + "\n")
    print(json.dumps(result, indent=1, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
