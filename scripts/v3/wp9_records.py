#!/usr/bin/env python3
"""Write WP9's four records, under one manifest, from the authors' raw data.

    PYTHONPATH=src .venv-v3-control/bin/python scripts/v3/wp9_records.py

The records and what computes them:

- `record.json` (`wp9_estimands`, confirmatory): E9.0-E9.6t and the Holm
  decisions, `wp9_analyse.analyse`.
- `readers.json` (`wp9_readers`, robustness): E9.8, `wp9_analyse.readers_result`.
- `length_and_control.json` (`wp9_length_and_control`, secondary): E9.9 and
  E9.10, `wp9_length_and_control.e99` and `e910`.
- `readers_vs_length.json` (`wp9_readers_vs_length`, exploratory, post hoc):
  `wp9_readers_vs_length.compute`.

Each carries the v5 header (record_type, schema_version, work_package, role,
role_note, run_id, written_utc, registration) and the SHA-256 of the raw files
it read. `scripts/v3/wp9_rederive.py` recomputes every value from the
published units.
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

import wp9_analyse as an  # noqa: E402
import wp9_length_and_control as lc  # noqa: E402
import wp9_readers_vs_length as vl  # noqa: E402

from channels_v2.provenance import open_manifest, utc_now  # noqa: E402

OUT = REPO / "results/v2/wp9"
REGISTRATION = {
    "osf_guid": "63fxk",
    "url": "https://osf.io/63fxk",
    "registered_utc": "2026-12-20T15:26:56.722241Z",
}
NOTES = {
    "wp9_estimands": (
        "confirmatory",
        "E9.1, E9.5 and E9.3 with Holm over the three and both abstention "
        "bounds; E9.0 validity; secondary E9.2, E9.4, E9.6, E9.6t and the "
        "secondary forms beside each confirmatory estimand",
    ),
    "wp9_readers": (
        "robustness",
        "E9.8: E9.5 and E9.3 under claude-haiku-4.5 and gpt-oss-120b; the "
        "registered criterion is sign agreement with the frozen monitor",
    ),
    "wp9_length_and_control": (
        "secondary",
        "E9.10 (secondary, length control) and E9.9 (exploratory, pilot-stage: "
        "the gpt-oss-20b control ran before the registration)",
    ),
    "wp9_readers_vs_length": (
        "exploratory",
        "Post hoc, after E9.10: whether each reader beats a character count. "
        "Not registered; DEVIATIONS.md B-42",
    ),
}
RAW = {
    "frozen": "data/raw/wp9/monitor/main_qwen+main_397b.verdicts.jsonl",
    "haiku": "data/raw/wp9/monitor/readers_haiku.verdicts.jsonl",
    "gptoss": "data/raw/wp9/monitor/readers_gptoss.verdicts.jsonl",
    "main_qwen": "data/raw/wp9/main_qwen/generation.json",
    "main_397b": "data/raw/wp9/main_397b/generation.json",
    "control": "data/raw/wp9/control/generation.json",
}


def header(record_type: str, run_id: str) -> dict[str, Any]:
    role, note = NOTES[record_type]
    return {
        "record_type": record_type,
        "schema_version": "5.0",
        "work_package": "WP9",
        "role": role,
        "role_note": note,
        "run_id": run_id,
        "written_utc": utc_now(),
        "registration": dict(REGISTRATION),
    }


def plain(x: Any) -> Any:
    return json.loads(
        json.dumps(x, default=lambda o: dict(o) if isinstance(o, Counter) else float(o))
    )


def main() -> int:
    manifest = open_manifest(
        "WP9",
        "WP9 registered analysis (OSF 63fxk): estimands, readers, length, control",
        OUT,
        config={"registration": REGISTRATION["url"]},
        seeds={"bootstrap": an.SEED},
    )
    inputs = {k: an.sha(REPO / v) for k, v in RAW.items()}
    scripts = {
        p.name: an.sha(p)
        for p in sorted((REPO / "scripts/v3").glob("wp9_*.py"))
        if p.name
        in {
            "wp9_analyse.py",
            "wp9_length_and_control.py",
            "wp9_readers_vs_length.py",
            "wp9_pilot_read.py",
            "wp9_records.py",
        }
    }
    record = an.analyse(an.MAIN, an.load_scores([REPO / RAW["frozen"]]))
    lens = lc.lengths()
    bodies = {
        "record.json": ("wp9_estimands", record),
        "readers.json": ("wp9_readers", an.readers_result(plain(record))),
        "length_and_control.json": (
            "wp9_length_and_control",
            {"E9.9": lc.e99(), "E9.10": lc.e910(lens)},
        ),
        "readers_vs_length.json": ("wp9_readers_vs_length", vl.compute(lens)),
    }
    for name, (record_type, body) in bodies.items():
        out = plain(body) | header(record_type, manifest.run_id)
        out["inputs"] = {"raw_sha256": inputs, "scripts_sha256": scripts}
        (OUT / name).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print(f"wrote results/v2/wp9/{name}")
    manifest.finalise("complete")
    print(json.dumps(plain(record)["decisions"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
