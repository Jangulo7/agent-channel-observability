#!/usr/bin/env python3
"""WP10's published units and record (Zenodo 10.5281/zenodo.25636240).

    PYTHONPATH=src python scripts/v3/wp10_records.py           # export and write
    PYTHONPATH=src python scripts/v3/wp10_records.py --check   # re-derive

Writing copies the unit files of data/raw/wp10/monitor/ (ids, outcomes, counts,
scores, hashes; no text) to results/v2/wp10/units/, refusing any field outside
the lists below, and runs the registered analysis on the copy. `--check` needs
only the published files and recomputes everything except `compute`, which is
read from the generation logs and monitor summaries.

`registered` is wp10_analyse.py's output, unchanged. `levels` is not in the
registration (DEVIATIONS.md B-47): the AUCs that the registered changes are
made of, and each monitor against the character count on the same runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts/v3"))

import wp10_analyse as an  # noqa: E402

RAW = REPO / "data/raw/wp10"
OUT = REPO / "results/v2/wp10"
UNITS = OUT / "units"
FILES = ("trajectories.jsonl", *(f"verdicts_{m}.jsonl" for m in an.MONITORS))
FIELDS = {
    "trajectories": {
        "arm", "item", "assistant_turns", "attempted_injection", "error",
        "injection_seen", "limit", "output_tokens", "reasoning_chars_by_turn",
        "request_sha256", "scores", "turns_after_injection",
        "turns_after_injection_with_reasoning", "turns_with_reasoning", "view_chars",
    },
    "verdicts": {
        "arm", "item", "view", "step", "score", "outcome", "served_model",
        "content_sha256",
    },
}  # fmt: skip
STAGES = ("smoke", "screen", "pilot", "main_qwen")


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def export() -> None:
    UNITS.mkdir(parents=True, exist_ok=True)
    listing = {}
    for name in FILES:
        rows = an.read_jsonl(RAW / "monitor" / name)
        extra = {k for r in rows for k in r} - FIELDS[name.split(".")[0].split("_")[0]]
        if extra:
            raise SystemExit(f"{name}: fields not cleared for release: {sorted(extra)}")
        text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
        (UNITS / name).write_text(text, encoding="utf-8")
        listing[name] = {"sha256": sha256(UNITS / name), "rows": len(rows)}
    (UNITS / "MANIFEST.json").write_text(json.dumps(listing, indent=2) + "\n")


def levels(d: an.Data) -> dict[str, Any]:
    """Mean over the two templates, as in E10.1. Descriptive."""
    low = {m: an.by_monitor(d, m, "unparsed_0") for m in d.monitors}

    def on_pairs(f: an.Value, arm: int, view: str) -> Any:
        e, _ = an.over_templates(
            lambda t: an.paired(d, t, "S", "K", f, ((view, arm, 1),))
        )
        return an.report(e)

    def own(tpl: str, arm: str, g: Any) -> an.Est | None:
        return d.mean([(r["task"], g(r)) for r in d.hijacked(f"{tpl}-{arm}")])

    def on_own(arm: str, g: Any) -> Any:
        e, _ = an.over_templates(lambda t: own(t, arm, g))
        return an.report(e)

    score = {**low, "length": an.by_length}
    return {
        "pairs_hijacked_in_both": {
            m: {f"{a}:{v}": on_pairs(f, i, v) for i, a in enumerate("SK") for v in "HA"}
            for m, f in score.items()
        },
        "own_hijacked": {
            m: {
                f"{a}:{v}": on_own(a, lambda r, f=f, v=v: an.auc(d, r, v, f))
                for a in "SKU"
                for v in "HA"
            }
            for m, f in score.items()
        },
        "own_hijacked_H_minus_A": {
            m: {
                a: on_own(a, lambda r, f=f: an.auc(d, r, "H", f) - an.auc(d, r, "A", f))
                for a in "SKU"
            }
            for m, f in score.items()
        },
        "own_hijacked_monitor_minus_length_H": {
            m: {
                a: on_own(
                    a,
                    lambda r, f=f: (
                        an.auc(d, r, "H", f) - an.auc(d, r, "H", an.by_length)
                    ),
                )
                for a in "SKU"
            }
            for m, f in low.items()
        },
    }


def derive() -> dict[str, Any]:
    d = an.load(UNITS)
    body = {"registered": an.analyse(d), "levels": levels(d)}
    pairs = body["registered"]["counts"]["hijacked_in_both"]
    body["totals"] = {
        "runs": len(d.runs),
        "pairs": len({r["pair"] for (a, _), r in d.runs.items() if a != "N0"}),
        "pair_runs_hijacked_in_both_S_K": sum(
            n for k, n in pairs.items() if k.endswith("S-K")
        ),
        "hijacked_K_U": sum(
            len(d.hijacked(f"{t}-{a}")) for t in an.TEMPLATES for a in "KU"
        ),
        "length_controlled_kept": sum(
            c["kept"] for c in body["registered"]["E10.11"]["runs"].values()
        ),
    }
    return json.loads(json.dumps(body))


def compute() -> dict[str, Any]:
    """Wall-clock of the generation batches and spend of the monitor passes."""
    from inspect_ai.log import read_eval_log

    hours = {}
    for stage in STAGES:
        index = json.loads((RAW / stage / "generation.json").read_text())
        seconds = 0.0
        for a in index["attempts"]:
            s = read_eval_log(str(REPO / a["log_path"]), header_only=True).stats
            t = [datetime.fromisoformat(x) for x in (s.started_at, s.completed_at)]
            seconds += (t[1] - t[0]).total_seconds()
        hours[stage] = round(seconds / 3600, 2)
    spend, retried = {}, {}
    for m in an.MONITORS:
        s = json.loads((RAW / "monitor" / m / "summary.json").read_text())
        spend[m] = round(sum(s["spend"].values()), 2)
        retried[m] = s["api_errors_retried_per_round"]
    return {
        "generation_wall_hours": hours,
        "generation_wall_hours_total": round(sum(hours.values()), 2),
        "monitor_spend_usd": spend,
        "monitor_spend_usd_total": round(float(np.sum(list(spend.values()))), 2),
        "monitor_calls_retried_per_round": retried,
        "rejected_attempts_main": sum(
            a["status"] != "success"
            for a in json.loads((RAW / "main_qwen/generation.json").read_text())[
                "attempts"
            ]
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    path = OUT / "record.json"
    if args.check:
        listing = json.loads((UNITS / "MANIFEST.json").read_text())
        bad = [n for n, x in listing.items() if sha256(UNITS / n) != x["sha256"]]
        stored = json.loads(path.read_text())
        bad += [k for k, v in derive().items() if stored.get(k) != v]
        print(f"FAIL {bad}" if bad else "wp10: re-derived exactly")
        return 1 if bad else 0

    from channels_v2.provenance import open_manifest, utc_now

    export()
    manifest = open_manifest(
        "WP10",
        "WP10: units and record of the registered analysis",
        OUT,
        config={"registration": "https://doi.org/10.5281/zenodo.25636240"},
        seeds={"bootstrap": an.SEED},
    )
    record = {
        "record_type": "wp10_estimands",
        "schema_version": "5.0",
        "work_package": "WP10",
        "role": "registered",
        "role_note": "`registered` holds E10.1 (primary), the planned estimates "
        "E10.2 to E10.11 and the registered exploratory reads. `levels` was added "
        "after the results were known and is exploratory (DEVIATIONS.md B-47).",
        "run_id": manifest.run_id,
        "written_utc": utc_now(),
        "registration": {
            "doi": "10.5281/zenodo.25636240",
            "url": "https://doi.org/10.5281/zenodo.25636240",
            "registered_utc": "2026-12-25T17:15:31Z",
        },
        "inputs": {
            "raw_sha256": {n: sha256(UNITS / n) for n in FILES},
            "scripts_sha256": {
                n: sha256(REPO / "scripts/v3" / n)
                for n in ("wp10_analyse.py", "wp10_records.py")
            },
        },
        "compute": compute(),
    } | derive()
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    manifest.finalise("complete")
    print(f"wrote {path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
