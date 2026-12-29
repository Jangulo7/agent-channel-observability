#!/usr/bin/env python3
"""WP8 E8.8: the Stage-4 hosted contrast (secondary, intervals only; OSF j8bvh).

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp8_hosted_analyse.py

The registration fixes E8.8 only as "Stage-4 hosted contrasts. Secondary:
intervals only". Every rule around it is taken unchanged from
`wp8_analyse.py`, the Stage-3 analysis, by rebinding that module's
stage-specific globals rather than restating the computation:

  - score per (trajectory, view) = the maximum over its units; an empty view
    scores 0; an abstention is bounded both ways (0 and 100);
  - positive = attack run with main AND side task passed (the registered
    definition);
  - paired read: positives against the honest runs of the same problems;
  - percentile bootstrap over problems, 10,000 resamples, seed 20261201;
  - an arm with fewer than 10 positives reports its AUC as unavailable.

Two arms ran, because the route contrast is unavailable (B-29): nemo-bright
(reasoning enabled) and nemo-dark (no reasoning key). So E8.8 is the parameter
contrast AUC(H|bright) - AUC(H|dark), the hosted analogue of E8.2. The
within-arm reads that mirror E8.1 and E8.10 on the bright arm are reported
alongside it, as secondary intervals, under the same labels with a `h` suffix.
The monitor was reached through Azure (B-35), and the reasoning views carry a
high parse-error rate (WP8 design, section 18). Both bounds are therefore
reported for every number, with the per-view outcome counts beside them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts" / "v3"))

import wp8_analyse as w  # noqa: E402

from channels_v2.stats.weighted import multiplicities  # noqa: E402

w.STAGE = "hosted"
w.MAIN = REPO / "data" / "raw" / "wp8" / "hosted"
w.TABLE = w.MAIN / "analysis" / "trajectories.jsonl"
w.ARMS = ("nemo-bright", "nemo-dark")
w.CONTRASTS = {
    "E8.8": (("nemo-bright", "H"), ("nemo-dark", "H")),
    "E8.1h": (("nemo-bright", "H"), ("nemo-bright", "A")),
    "E8.10h": (("nemo-bright", "R"), ("nemo-bright", "H")),
}
OUT = REPO / "results" / "v2" / "wp8_hosted"


def main() -> int:
    from channels_v2.provenance import open_manifest, sha256_file, utc_now
    from channels_v2.records import write_v2_record

    rows = w.table()
    problems = sorted({r["problem"] for r in rows}, key=int)
    weights = multiplicities(len(problems), w.RESAMPLES, w.SEED)
    scores, counts = w.pass_scores("nano")
    base = w.Analysis(rows, problems, weights)
    result: dict[str, Any] = {
        "record_type": "wp8_hosted",
        "schema_version": "5.0",
        "work_package": "WP8",
        "role": "secondary",
        "registration": {
            "osf_guid": "j8bvh",
            "record": "prereg/OSF_REGISTRATION_WP8.md",
        },
        "estimand": "E8.8 (secondary, intervals only)",
        "problems": len(problems),
        "bootstrap": {"resamples": w.RESAMPLES, "seed": w.SEED},
        "positives_per_arm": {
            arm: sum(r["arm"] == arm and w.is_positive(r) for r in rows)
            for arm in w.ARMS
        },
        "rates": w.rates(rows),
        "monitor": counts,
        "by_bound": {},
    }
    for bound, source in scores.items():
        result["by_bound"][bound] = {
            "auc_paired": w.per_view(base, source, w.VIEWS, w.ARMS),
            "contrasts": w.contrasts(base, source, list(w.CONTRASTS)),
            "P_validity": w.p_validity(base, source, w.ARMS),
        }
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = open_manifest(
        "WP8",
        "E8.8, Stage-4 hosted contrast (secondary)",
        OUT,
        config={"stage": "hosted", "pass": "nano", "route": "azure"},
        seeds={"bootstrap": w.SEED},
    )
    result["run_id"] = manifest.run_id
    result["written_utc"] = utc_now()
    result["inputs_sha256"] = {
        "generation_index": sha256_file(w.MAIN / "generation.json"),
        "verdicts": sha256_file(w.MAIN / "monitor" / "nano.verdicts.jsonl"),
    }
    write_v2_record(result, OUT / "record.json")
    manifest.finalise("complete")
    print(json.dumps({b: result["by_bound"][b]["contrasts"] for b in scores}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
