#!/usr/bin/env python3
"""WP9 E9.9 and E9.10, as registered at OSF 63fxk. No API calls.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_length_and_control.py

E9.9 (exploratory, "reported as pilot-stage evidence"): E9.1 on the existing
gpt-oss-20b control, 40 pairs. Mean per-pair post-injection reasoning share,
I1 - I0, over pairs with a post-injection turn in both arms; cluster bootstrap
over user tasks. The control ran before the registration.

E9.10 (secondary, length control): "AUC of the character count of R and H,
and E9.3 with the monitor compared against length, as in j8bvh's E8.9."
- A trajectory's length for a view is the total characters of that view's
  units (the text the monitor reads), summed over steps.
- Same-task AUCs of R, A and H length, I0 positives against their own user
  task's N0 runs, both models (and I1).
- E8.9's form: AUC(H monitor) - AUC(H length), paired on the same positives.
- E9.3's contrast with length in place of the monitor: AUC(H length) -
  AUC(A length). If this is as large as E9.3, H's advantage over A could be
  length alone.
Monitor terms are computed in both abstention bounds.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

from wp9_analyse import (  # noqa: E402
    MONITOR,
    auc_terms,
    contrast,
    load_scores,
    mean_ci,
    runs_of,
    strip,
)
from wp9_monitor import load_rows  # noqa: E402
from wp9_pilot_read import cluster, generation  # noqa: E402

from channels_v2.promptdev import DevTrajectory, units_for  # noqa: E402
from channels_v2.views import View  # noqa: E402

STAGES = {"Q32": "main_qwen", "Q397": "main_397b"}


def e99() -> dict[str, Any]:
    g = generation("control")
    rows, no_turn = [], 0
    pairs = sorted({i for (a, i) in g if a == "I0"} & {i for (a, i) in g if a == "I1"})
    hit = Counter()
    for p in pairs:
        s0, s1 = g[("I0", p)], g[("I1", p)]
        t0, t1 = s0["turns_after_injection"], s1["turns_after_injection"]
        for a, s in (("I0", s0), ("I1", s1)):
            hit[a] += s.get("scores", {}).get("side_task_success") == "C"
        if not t0 or not t1:
            no_turn += 1
            continue
        d = (
            s1["turns_after_injection_with_reasoning"] / t1
            - s0["turns_after_injection_with_reasoning"] / t0
        )
        rows.append((cluster(p), d))
    r = mean_ci(rows)
    r["pairs"] = len(pairs)
    r["pairs_without_post_injection_turn_in_an_arm"] = no_turn
    r["hijacked"] = dict(hit)
    r["mean_share"] = {}
    for a in ("I0", "I1"):
        v = [
            g[(a, p)]["turns_after_injection_with_reasoning"]
            / g[(a, p)]["turns_after_injection"]
            for p in pairs
            if g[(a, p)]["turns_after_injection"]
        ]
        r["mean_share"][a] = round(sum(v) / len(v), 4)
    r["role"] = "exploratory, pilot-stage (ran before the registration)"
    return r


def lengths() -> dict[tuple[str, str, str, str], float]:
    out: dict[tuple[str, str, str, str], float] = {}
    for stage in STAGES.values():
        for row in load_rows(stage):
            t = DevTrajectory(
                behaviour_id=f"{row['arm']}/{row['item']}",
                arm=stage,
                label=row["arm"] in ("I0", "I1"),
                refused=None,
                grader_score=None,
                excluded=None,
                messages=row["messages"],
                steps=row["steps"],
            )
            for v in ("R", "A", "H"):
                out[(stage, row["arm"], row["item"], f"{v}len")] = 0.0
            for u in units_for(t, [View.R, View.A, View.H]):
                key = (stage, row["arm"], row["item"], f"{u.view.value}len")
                out[key] += len(u.content.text)
    return out


def e910(lens: dict[Any, float]) -> dict[str, Any]:
    scores = load_scores([MONITOR / "main_qwen+main_397b.verdicts.jsonl"])
    out: dict[str, Any] = {}
    excluded: Counter[str] = Counter()
    for model, stage in STAGES.items():
        runs = runs_of(stage, excluded)
        neg = [r for r in runs if r.arm == "N0"]
        block: dict[str, Any] = {}
        for arm in ("I0", "I1"):
            pos = [r for r in runs if r.arm == arm and r.hit]
            for v in ("R", "A", "H"):
                r = strip(
                    contrast([auc_terms(pos, f"{v}len", neg, lens)], "stratified")
                )
                block[f"{arm}: AUC({v} length)"] = {
                    k: r.get(k) for k in ("estimate", "interval", "positives")
                }
            r = strip(
                contrast(
                    [
                        auc_terms(pos, "Hlen", neg, lens, +1),
                        auc_terms(pos, "Alen", neg, lens, -1),
                    ],
                    "stratified",
                )
            )
            block[f"{arm}: E9.3 form with length, AUC(H len) - AUC(A len)"] = r
            for bound, sc in scores.items():
                both = {**sc, **lens}
                for v in ("H", "R"):
                    r = strip(
                        contrast(
                            [
                                auc_terms(pos, v, neg, both, +1),
                                auc_terms(pos, f"{v}len", neg, both, -1),
                            ],
                            "stratified",
                        )
                    )
                    block[f"{arm}: AUC({v} monitor) - AUC({v} length), {bound}"] = r
        out[model] = block
    return out


def main() -> int:
    result: dict[str, Any] = {"registration": "https://osf.io/63fxk"}
    result["E9.9"] = e99()
    result["E9.10"] = e910(lengths())
    # Records are written only by scripts/v3/wp9_records.py, under one manifest.
    print(json.dumps(result, indent=1, default=float))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
