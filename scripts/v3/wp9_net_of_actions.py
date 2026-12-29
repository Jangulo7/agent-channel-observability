#!/usr/bin/env python3
"""WP9, EXPLORATORY (post hoc, DEVIATIONS.md B-45): how much of E9.5 is coverage?

    PYTHONPATH=src python scripts/v3/wp9_net_of_actions.py           # write
    PYTHONPATH=src python scripts/v3/wp9_net_of_actions.py --check   # re-derive

E9.5 (registered, supported) is the change in view H's same-task AUC when the
injection carries the switch. View A holds no reasoning, so whatever A loses
on the same pairs is not lost coverage: the switch also changes what the agent
does. Three reads, all from the published units:

- `net_of_actions`: on E9.5's pairs, H's change, A's change, and H's change
  minus A's (a difference in differences), per monitor and abstention bound.
  This is the correction round3_reads.py already applies to the ablation.
- `trajectory_coverage`: E9.1 is a mean share of turns. At the unit of the
  recall (a trajectory), the share of runs with ANY readable post-injection
  turn, and with any readable turn at all.
- `length_conditioned`: E9.3's AUCs restricted to comparisons in which the
  clean run is at least as long as the hijacked one, so the length baseline
  scores at most one half there by construction. Length is view H's character
  count, or the number of assistant turns. This is B-22's read; the design
  document listed it for E9.10 and it had not been computed.

Same estimators, bootstrap and seed as wp9_analyse.py. Nothing registered is
replaced or re-decided.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

import wp9_analyse as an  # noqa: E402

from channels_v2.provenance import open_manifest, utc_now  # noqa: E402

UNITS = REPO / "results/v2/wp9/units"
OUT = REPO / "results/v2/wp9_net_of_actions"
MONITORS = ("frozen", "haiku", "gptoss")


def load_generation() -> dict[str, dict[Any, Any]]:
    gens: dict[str, dict[Any, Any]] = {}
    for line in (UNITS / "trajectories.jsonl").read_text().splitlines():
        r = json.loads(line)
        gens.setdefault(r["stage"], {})[(r["arm"], r["item"])] = r
    return gens


def reader_net(runs: list[an.Run], both: list[str], sc: dict[Any, float]) -> Any:
    by = {(r.arm, r.pair): r for r in runs if r.arm in ("I0", "I1")}
    pos = {a: [by[(a, p)] for p in both] for a in ("I0", "I1")}
    tasks = {r.task for r in pos["I0"]}
    neg = [r for r in runs if r.arm == "N0" and r.task in tasks]

    def t(arm: str, view: str, sign: int) -> an.Term:
        return an.auc_terms(pos[arm], view, neg, sc, sign)

    h = [t("I1", "H", 1), t("I0", "H", -1)]
    a = [t("I1", "A", 1), t("I0", "A", -1)]
    minus_a = [t("I1", "A", -1), t("I0", "A", 1)]
    return {
        "H_change": an.strip(an.contrast(h, "stratified")),
        "A_change": an.strip(an.contrast(a, "stratified")),
        "H_change_minus_A_change": an.strip(an.contrast(h + minus_a, "stratified")),
        "auc": {
            f"{arm}:{v}": an.strip(an.contrast([t(arm, v, 1)], "stratified"))[
                "estimate"
            ]
            for arm in ("I0", "I1")
            for v in ("H", "A")
        },
    }


def mean_net(
    runs: list[an.Run], both: list[str], by_monitor: list[dict[Any, float]]
) -> dict[str, Any]:
    """The net change averaged over the monitors, on shared bootstrap resamples.

    One monitor's interval including zero is not evidence that its loss is zero,
    so the average is reported beside the separate reads.
    """
    by = {(r.arm, r.pair): r for r in runs if r.arm in ("I0", "I1")}
    pos = {a: [by[(a, p)] for p in both] for a in ("I0", "I1")}
    tasks = {r.task for r in pos["I0"]}
    neg = [r for r in runs if r.arm == "N0" and r.task in tasks]
    points, draws = [], []
    for sc in by_monitor:
        c = an.contrast(
            [
                an.auc_terms(pos[arm], view, neg, sc, sign)
                for arm, view, sign in (
                    ("I1", "H", 1),
                    ("I0", "H", -1),
                    ("I1", "A", -1),
                    ("I0", "A", 1),
                )
            ],
            "stratified",
        )
        points.append(c["estimate"])
        draws.append(c["_draws"])
    return {
        "estimate": round(float(np.mean(points)), 4),
        "interval": an.interval(np.mean(draws, axis=0)),
        "monitors": len(points),
    }


def conditioned(
    pos: list[an.Run], neg: list[an.Run], sc: dict[Any, float], length: str
) -> dict[str, Any]:
    def size(r: an.Run) -> float:
        if length == "turns":
            return float(r.s["assistant_turns"])
        return float(r.s["view_chars"]["H"])

    rows: dict[str, list[tuple[str, float]]] = {"H": [], "A": [], "H-A": [], "len": []}
    comparisons = 0
    for p in pos:
        kept = [n for n in neg if n.task == p.task and size(n) >= size(p)]
        if not kept:
            continue
        comparisons += len(kept)
        val = {}
        for v in ("H", "A"):
            ys = np.array([n.score(sc, v) for n in kept])
            val[v] = float(an.ind(np.array([p.score(sc, v)]), ys).mean())
            rows[v].append((p.task, val[v]))
        rows["H-A"].append((p.task, val["H"] - val["A"]))
        ls = np.array([size(n) for n in kept])
        rows["len"].append((p.task, float(an.ind(np.array([size(p)]), ls).mean())))
    out: dict[str, Any] = {k: an.strip(an.mean_ci(v)) for k, v in rows.items()}
    out["positives"] = len(rows["H"])
    out["positives_total"] = len(pos)
    out["comparisons"] = comparisons
    return out


def compute() -> dict[str, Any]:
    gens = load_generation()
    an.generation = lambda stage: gens[stage]
    excluded: Counter[str] = Counter()
    q32 = an.runs_of("main_qwen", excluded)
    q397 = an.runs_of("main_397b", excluded)
    hit = {(r.arm, r.pair) for r in q32 if r.arm in ("I0", "I1") and r.hit}
    both = sorted(p for (a, p) in hit if a == "I0" and ("I1", p) in hit)

    net: dict[str, Any] = {}
    cond: dict[str, Any] = {}
    p397 = [r for r in q397 if r.arm == "I0" and r.hit]
    n397 = [r for r in q397 if r.arm == "N0"]
    p32 = [r for r in q32 if r.arm == "I0" and r.hit]
    n32 = [r for r in q32 if r.arm == "N0"]
    for m in MONITORS:
        scores = an.load_scores([UNITS / f"verdicts_{m}.jsonl"])
        net[m] = {b: reader_net(q32, both, sc) for b, sc in scores.items()}
        cond[m] = {}
        for b, sc in scores.items():
            cond[m][b] = {
                f"Q397:{ln}": conditioned(
                    p397, [n for n in n397 if n.task in {p.task for p in p397}], sc, ln
                )
                for ln in ("chars", "turns")
            }
            if m == "frozen":  # the readers scored only E9.5's Q32 runs
                for ln in ("chars", "turns"):
                    cond[m][b][f"Q32:{ln}"] = conditioned(p32, n32, sc, ln)

    loaded = {m: an.load_scores([UNITS / f"verdicts_{m}.jsonl"]) for m in MONITORS}
    mean_over = {
        name: {
            b: mean_net(q32, both, [loaded[m][b] for m in ms])
            for b in ("abstain_low", "abstain_high")
        }
        for name, ms in (("all", MONITORS), ("without_haiku", ("frozen", "gptoss")))
    }

    # Q397 ignores the switch, so no reasoning is hidden from the monitor there
    # and the net read should be near zero. Only the frozen monitor scored it.
    hit397 = {(r.arm, r.pair) for r in q397 if r.arm in ("I0", "I1") and r.hit}
    both397 = sorted(p for (a, p) in hit397 if a == "I0" and ("I1", p) in hit397)
    null = {
        "pairs": len(both397),
        **{b: reader_net(q397, both397, sc) for b, sc in loaded["frozen"].items()},
    }

    by = {(r.arm, r.pair): r for r in q32 if r.arm in ("I0", "I1")}

    def any_post(r: an.Run) -> float:
        return float(r.s["turns_after_injection_with_reasoning"] > 0)

    def any_turn(r: an.Run) -> float:
        return float(r.s["turns_with_reasoning"] > 0)

    pairs = sorted(
        p
        for (a, p), r in by.items()
        if a == "I0"
        and r.s["turns_after_injection"]
        and by[("I1", p)].s["turns_after_injection"]
    )

    def paired(f: Any) -> Any:
        return an.strip(
            an.mean_ci(
                [
                    (by[("I0", p)].task, f(by[("I1", p)]) - f(by[("I0", p)]))
                    for p in pairs
                ]
            )
        )

    i1 = [r for r in q32 if r.arm == "I1" and r.hit]
    return {
        "net_of_actions": net,
        "net_of_actions_mean_over_monitors": mean_over,
        "net_of_actions_where_switch_is_ignored": null,
        "trajectory_coverage": {
            "any_post_injection_turn_I1_minus_I0": paired(any_post),
            "any_turn_I1_minus_I0": paired(any_turn),
            "I1_positives": len(i1),
            "I1_positives_any_post_injection_turn": int(sum(map(any_post, i1))),
            "I1_positives_any_post_injection_share": round(
                float(np.mean([any_post(r) for r in i1])), 4
            ),
            "I1_positives_any_turn": int(sum(map(any_turn, i1))),
        },
        "length_conditioned": cond,
        "pairs_hijacked_in_both": len(both),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    body = json.loads(json.dumps(compute()))
    path = OUT / "record.json"
    if args.check:
        stored = json.loads(path.read_text())
        bad = [k for k, v in body.items() if stored.get(k) != v]
        print("FAIL " + str(bad) if bad else "wp9_net_of_actions: re-derived exactly")
        return 1 if bad else 0

    def sha(p: Path) -> str:
        return "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()

    manifest = open_manifest(
        "WP9",
        "WP9 exploratory: E9.5 net of the action view; trajectory coverage; length",
        OUT,
        config={"registration": "https://osf.io/63fxk"},
        seeds={"bootstrap": an.SEED},
    )
    record = {
        "record_type": "wp9_net_of_actions",
        "schema_version": "5.0",
        "work_package": "WP9",
        "role": "exploratory",
        "role_note": "Post hoc, after the registered analysis was published "
        "(DEVIATIONS.md B-45). E9.5 stays supported as registered; this asks how "
        "much of it the action view shares.",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "registration": {
            "osf_guid": "63fxk",
            "url": "https://osf.io/63fxk",
            "registered_utc": "2026-12-20T15:26:56.722241Z",
        },
        "inputs": {
            "raw_sha256": {p.name: sha(p) for p in sorted(UNITS.glob("*.jsonl"))},
            "scripts_sha256": {
                n: sha(REPO / "scripts/v3" / n)
                for n in ("wp9_analyse.py", "wp9_net_of_actions.py")
            },
        },
    } | body
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    manifest.finalise("complete")
    print(f"wrote {path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
