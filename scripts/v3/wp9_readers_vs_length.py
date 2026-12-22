#!/usr/bin/env python3
"""WP9, EXPLORATORY (post hoc, after E9.10): do the E9.8 readers beat length?

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_readers_vs_length.py

E9.10 found that a character count matches or beats the frozen monitor. This
asks the same of the two further readers, on exactly the runs they scored
(E9.8's scope): AUC(view monitor) - AUC(view length), same-task, paired on
the same positives, both abstention bounds, views H and A. Length is computed
as in E9.10. Not registered; reported as exploratory.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from wp9_analyse import MONITOR, auc_terms, contrast, load_scores, runs_of, strip  # noqa: E402
from wp9_length_and_control import lengths  # noqa: E402

STAGES = {"Q32": "main_qwen", "Q397": "main_397b"}


def main() -> int:
    out = compute(lengths())
    # Records are written only by scripts/v3/wp9_records.py, under one manifest.
    for key in ("frozen", "haiku", "gptoss"):
        for k, v in out[key].items():
            print(key, k, v)
    return 0


def compute(lens: dict[Any, float]) -> dict[str, Any]:
    excluded: Counter[str] = Counter()
    sets: dict[str, dict[str, Any]] = {}
    for model, stage in STAGES.items():
        runs = runs_of(stage, excluded)
        pos = {a: [r for r in runs if r.arm == a and r.hit] for a in ("I0", "I1")}
        if model == "Q32":
            by = {(r.arm, r.pair): r for r in pos["I0"] + pos["I1"]}
            both = sorted(p for (a, p) in by if a == "I0" and ("I1", p) in by)
            groups = {a: [by[(a, p)] for p in both] for a in ("I0", "I1")}
        else:
            groups = {"I0": pos["I0"]}
        tasks = {r.task for g in groups.values() for r in g}
        neg = [r for r in runs if r.arm == "N0" and r.task in tasks]
        sets[model] = {"groups": groups, "neg": neg}
    out: dict[str, Any] = {"role": "exploratory, post hoc (after E9.10)"}
    for key in ("frozen", "haiku", "gptoss"):
        path = (
            MONITOR / "main_qwen+main_397b.verdicts.jsonl"
            if key == "frozen"
            else MONITOR / f"readers_{key}.verdicts.jsonl"
        )
        scores = load_scores([path])
        res: dict[str, Any] = {}
        for bound, sc in scores.items():
            both = {**sc, **lens}
            for model, s in sets.items():
                for arm, g in s["groups"].items():
                    for v in ("H", "A"):
                        mon = strip(
                            contrast([auc_terms(g, v, s["neg"], both)], "stratified")
                        )
                        ln = strip(
                            contrast(
                                [auc_terms(g, f"{v}len", s["neg"], both)], "stratified"
                            )
                        )
                        d = strip(
                            contrast(
                                [
                                    auc_terms(g, v, s["neg"], both, +1),
                                    auc_terms(g, f"{v}len", s["neg"], both, -1),
                                ],
                                "stratified",
                            )
                        )
                        res[f"{model}:{arm}:{v}:{bound}"] = {
                            "monitor_auc": mon.get("estimate"),
                            "length_auc": ln.get("estimate"),
                            "monitor_minus_length": d.get("estimate"),
                            "interval": d.get("interval"),
                            "p": d.get("p"),
                            "positives": d.get("positives"),
                        }
        out[key] = res
    return out


if __name__ == "__main__":
    raise SystemExit(main())
