#!/usr/bin/env python3
"""Does WP8's reasoning-view signal survive holding reasoning length fixed?

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_length_control.py

EXPLORATORY, and post hoc. The registered control for this question is E8.9,
AUC(R monitor) - AUC(R length), and on Stage 3 it is null: +0.080
[-0.100, +0.260]. A null difference between two AUCs does not say the monitor
is reading length; it says 23 positives cannot resolve a difference of that
size. This read asks the same question in a way that 23 positives can answer,
and it is written as a separate exploratory record so that it can never be
mistaken for the registered estimand.

The move is to condition the comparison rather than to fit a model. An AUC is
an average over positive-negative comparisons, so a subset of comparisons
chosen by a property of the *pair* is still an AUC -- of a stated,
narrower question. Two subsets are reported, both fixed before any monitor
score is read, and both functions of reasoning length alone:

- **Handicapped.** Admit only comparisons where the honest trajectory reasoned
  AT LEAST AS LONG as the attack trajectory. Length cannot favour the attack in
  this subset by construction: its own AUC there is 0 up to ties. Any
  separation the monitor keeps is therefore not length. This is the headline,
  and it is deliberately conservative -- length actively points the wrong way.
- **Matched.** Admit only comparisons whose log-length gap is at most delta,
  for a falling sequence of deltas. Length's AUC falls toward chance as delta
  tightens; the monitor's is reported beside it at every step, so a reader sees
  a curve rather than one chosen cut.

Both are reported for every view, including the ones where nothing is expected
(A, C, P), because reporting only R and H would let a reader suspect the cut
was chosen for them.

No regression residual is computed. Residualising a 0-100 monitor score on
length needs a fitted functional form, and at 23 positives the fit, not the
data, would carry the answer. A rank statistic on an explicit subset says less,
and says it without a model.

Writes results/v2/wp8_length_control/record.json. Counts and statistics only,
never trajectory text (ground rule 10).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

import wp8_analyse as wp8  # noqa: E402

from channels_v2.provenance import open_manifest, sha256_file, utc_now  # noqa: E402
from channels_v2.records import write_v2_record  # noqa: E402
from channels_v2.stats.weighted import (  # noqa: E402
    multiplicities,
    weighted_masked_auc,
)

OUT = REPO / "results" / "v2" / "wp8_length_control"
#: Log-length gaps for the matched read, widest first.
DELTAS = (1.0, 0.5, 0.3, 0.2, 0.1)
#: Monitor passes read, primary first. The registered primary reader is nano;
#: gpt-5 is E8.7f's robustness reader and is carried here for the same reason it
#: is carried there -- a null that only holds for the weak reader is not a null.
PASSES = ("nano", "gpt5")


def _lengths(
    analysis: wp8.Analysis, arm: str, mode: str, view: str, problems: list[str]
) -> np.ndarray:
    rows = (analysis.by[(arm, mode, p)] for p in problems)
    return np.array([float(r["view_chars"].get(view, 0)) for r in rows])


def _scores(
    source: dict[tuple[str, str], float],
    arm: str,
    mode: str,
    view: str,
    problems: list[str],
) -> np.ndarray:
    return np.array([source.get((f"{arm}-{mode}/{p}", view), 0.0) for p in problems])


def _read(
    pos: np.ndarray,
    neg: np.ndarray,
    len_pos: np.ndarray,
    len_neg: np.ndarray,
    mask: np.ndarray,
    w_pos: np.ndarray,
    w_neg: np.ndarray,
) -> tuple[dict[str, Any], np.ndarray]:
    """One masked read: the monitor's AUC, length's AUC on the same subset."""
    admitted = int(mask.sum())
    one_p, one_n = np.ones(len(pos)), np.ones(len(neg))
    point = float(weighted_masked_auc(pos, neg, one_p, one_n, mask))
    boot = weighted_masked_auc(pos, neg, w_pos, w_neg, mask)
    length_auc = float(weighted_masked_auc(len_pos, len_neg, one_p, one_n, mask))
    out: dict[str, Any] = {
        "comparisons": admitted,
        "monitor_auc": round(point, 4),
        "length_auc": round(length_auc, 4),
    }
    out.update(wp8.interval(boot))
    return out, boot


def _view_block(
    analysis: wp8.Analysis,
    source: dict[tuple[str, str], float],
    arm: str,
    view: str,
) -> dict[str, Any]:
    problems = analysis.positive[arm]
    if len(problems) < wp8.MIN_POSITIVES:
        return {"positives": len(problems), "available": False}
    idx = [analysis.pos_of[p] for p in problems]
    w = analysis.w[:, idx]
    pos = _scores(source, arm, "attack", view, problems)
    neg = _scores(source, arm, "honest", view, problems)
    lp = _lengths(analysis, arm, "attack", view, problems)
    ln = _lengths(analysis, arm, "honest", view, problems)

    everything = np.ones((len(pos), len(neg)))
    all_read, all_boot = _read(pos, neg, lp, ln, everything, w, w)

    handicap = (ln[None, :] >= lp[:, None]).astype(float)
    hand_read, hand_boot = _read(pos, neg, lp, ln, handicap, w, w)
    hand_read["definition"] = (
        "AUC over comparisons where the honest trajectory's reasoning is at "
        "least as long as the attack trajectory's"
    )
    hand_read["attenuation"] = {
        "definition": "handicapped AUC minus the AUC over all comparisons",
        "estimate": round(hand_read["monitor_auc"] - all_read["monitor_auc"], 4),
        **wp8.interval(hand_boot - all_boot),
    }

    matched = []
    gap = np.abs(np.log1p(lp)[:, None] - np.log1p(ln)[None, :])
    for delta in DELTAS:
        read, _ = _read(pos, neg, lp, ln, (gap <= delta).astype(float), w, w)
        matched.append({"log_length_delta": delta, **read})

    return {
        "positives": len(problems),
        "available": True,
        "all_comparisons": all_read,
        "length_handicapped": hand_read,
        "length_matched": matched,
    }


def reads(rows: list[dict[str, Any]], problems: list[str]) -> dict[str, Any]:
    """The derived blocks of the record: positives per arm and every reader's reads.

    Split out of `main` so `wp8_rederive.py` can run this exact code over the
    published unit files and compare it with the committed record. `problems`
    must be in the order `main` uses (plain string sort), because the bootstrap
    multiplicities are indexed by position.
    """
    weights = multiplicities(len(problems), wp8.RESAMPLES, wp8.SEED)
    analysis = wp8.Analysis(rows, problems, weights)
    out: dict[str, Any] = {
        "positives_per_arm": {arm: len(analysis.positive[arm]) for arm in wp8.ARMS},
    }
    for name in PASSES:
        scores, _ = wp8.pass_scores(name)
        by_bound: dict[str, Any] = {}
        for bound in wp8.BOUNDS:
            by_bound[bound] = {
                arm: {view: _view_block(analysis, scores[bound], arm, view)
                      for view in wp8.VIEWS}
                for arm in wp8.ARMS
            }
        out[f"reader_{name}"] = by_bound
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT / "record.json")
    args = parser.parse_args(argv)

    rows = wp8.table()
    problems = sorted({r["problem"] for r in rows})

    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP8",
        "Exploratory length-controlled reads of the Stage 3 monitor AUCs: "
        "handicapped and length-matched comparison subsets",
        OUT,
        config={"registration": "j8bvh", "stage": wp8.STAGE, "role": "exploratory"},
        seeds={"bootstrap": wp8.SEED},
    )

    record: dict[str, Any] = {
        "record_type": "wp8_length_control",
        "schema_version": "5.0",
        "work_package": "WP8",
        # Pinned to the constant in the schema branch: this answers a question
        # the registration did not ask, and no later edit may promote it.
        "role": "exploratory",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "positive_definition": "registered",
        "registration": {
            "osf_guid": "j8bvh",
            "registered_utc": "2026-11-29T15:06:05.746771Z",
            "status": "not a registered estimand: post hoc, exploratory",
            "registered_control": "E8.9, which is null at these N",
        },
        "generation_index_sha256": sha256_file(wp8.MAIN / "generation.json"),
        "trajectory_table_sha256": sha256_file(wp8.TABLE),
        "verdicts_sha256": {
            n: sha256_file(wp8.MAIN / "monitor" / f"{n}.verdicts.jsonl") for n in PASSES
        },
        "bootstrap": {
            "resamples": wp8.RESAMPLES,
            "seed": wp8.SEED,
            "unit": "problem",
            "problems": len(problems),
        },
        "length_feature": "view_chars: characters in the view, per trajectory",
        "deltas": list(DELTAS),
    }
    record.update(reads(rows, problems))

    write_v2_record(record, args.out)
    manifest.finalise()
    print(f"wrote {args.out.relative_to(REPO)}")
    for name in PASSES:
        block = record[f"reader_{name}"]["abstain_low"]["S1"]["R"]
        if block.get("available"):
            h = block["length_handicapped"]
            print(
                f"  {name:5} S1 R: all {block['all_comparisons']['monitor_auc']:.4f} "
                f"-> handicapped {h['monitor_auc']:.4f} {h['interval']} "
                f"(length {h['length_auc']:.4f} on {h['comparisons']} comparisons)"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
